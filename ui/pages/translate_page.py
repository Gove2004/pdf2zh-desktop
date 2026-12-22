# -*- coding: utf-8 -*-
"""翻译页：左侧参数面板 + 右侧 PDF 预览。

- 翻译服务的密钥/地址/模型直接内联在服务下拉框下方，不再弹独立小窗
- 只保留 3 个服务：Bing / Google / AI（AI 就是 OpenAI 兼容接口，无预设）
- 没有任何快捷键
"""
from __future__ import annotations

import logging
import os
import re
import time
from enum import Enum
from pathlib import Path
from string import Template

import fitz
from PyQt5.QtCore import Qt, QUrl, QThread, QTimer, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit,
    QFileDialog, QProgressBar, QTextEdit, QGroupBox, QCheckBox, QSpinBox,
    QMessageBox, QFrame, QScrollArea, QSizePolicy,
)

import app_paths
from ui.config import UserConfigManager
from ui.glossary import normalize_glossary_import, parse_glossary_text
from ui.services import LANG_MAP, PAGE_OPTIONS, SERVICE_ALIASES, SERVICES
from ui.translate_worker import TranslateWorker, get_translator_class, parse_page_range
from ui.pages.preview import PDFPreviewWidget
from ui.pages.service_panel import ServicePanel

logger = logging.getLogger(__name__)

# 左侧参数面板固定宽度（逻辑像素）
PANEL_WIDTH = 320
MAX_TEXT_IMPORT_BYTES = 1024 * 1024


class _PageState(Enum):
    IDLE = "idle"
    BUSY = "busy"
    CANCELING = "canceling"


class _ProbeWorker(QThread):
    """后台探测 PDF：总页数、前 5 页文字层/大图隐藏文字层，避免阻塞 UI。"""

    probed = pyqtSignal(str, int, int, int)

    def __init__(self, file_path: str, parent=None):
        super().__init__(parent)
        self._path = file_path

    def run(self):
        page_count = -1
        text_pages = 0
        image_text_pages = 0
        try:
            doc = fitz.open(self._path)
            try:
                page_count = doc.page_count
                n_check = min(5, page_count)
                for i in range(n_check):
                    page = doc[i]
                    if len((page.get_text() or "").strip()) > 30:
                        text_pages += 1
                    try:
                        area = page.rect.width * page.rect.height
                        big = any(
                            (bb["bbox"][2] - bb["bbox"][0]) * (bb["bbox"][3] - bb["bbox"][1]) > area * 0.5
                            for bb in page.get_image_info()
                        ) if area > 0 else False
                        cont = page.read_contents() or b""
                        if big and (b" 3 Tr" in cont or b"\n3 Tr" in cont):
                            image_text_pages += 1
                    except Exception:
                        pass
            finally:
                doc.close()
        except Exception:
            pass
        self.probed.emit(self._path, page_count, text_pages, image_text_pages)


class TranslatePage(QWidget):
    """翻译页。"""

    theme_toggle_requested = pyqtSignal()
    _preview_fullscreen = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_file = ""
        self.worker = None
        self._state = _PageState.IDLE
        self._pending_file: str | None = None
        self.page_count: int | None = None
        self._probe_workers: list[_ProbeWorker] = []
        self._scan_auto = False
        self.output_paths = {}
        self._loading_config = False
        self._status_base = ""
        self._started_at: float | None = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(450)
        self._save_timer.timeout.connect(self.save_current_config)
        self._elapsed_timer = QTimer(self)
        self._elapsed_timer.setInterval(1000)
        self._elapsed_timer.timeout.connect(self._tick_elapsed)

        self.setup_ui()
        self.load_saved_config()
        self.connect_auto_save()
        self._update_ai_controls()
        self._set_state(_PageState.IDLE)

    # ══════════════════════════════════════════════════════════
    #  界面
    # ══════════════════════════════════════════════════════════
    def setup_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # ── 左侧面板 ──
        left = QWidget()
        left.setObjectName("leftPanel")
        left.setFixedWidth(PANEL_WIDTH)
        self._left_panel = left
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(12, 10, 8, 10)
        left_layout.setSpacing(6)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }"
                             "QScrollArea > QWidget > QWidget { background: transparent; }")
        inner = QWidget()
        form = QVBoxLayout(inner)
        form.setContentsMargins(0, 0, 4, 0)
        form.setSpacing(6)
        scroll.setWidget(inner)
        left_layout.addWidget(scroll, 1)

        # ── 翻译服务（独立控件，内联 API 配置 + 测试）──
        self.service_panel = ServicePanel()
        self.service_combo = self.service_panel.service_combo
        self.test_conn_btn = self.service_panel.test_conn_btn
        form.addWidget(self.service_panel)

        # ── 语言 ──
        lang_row = QHBoxLayout()
        lang_row.setSpacing(4)
        self.lang_from_combo = QComboBox()
        self.lang_from_combo.addItems(list(LANG_MAP.keys()))
        self.lang_from_combo.setCurrentText("English")
        self.lang_from_combo.setAccessibleName("源语言")
        arrow = QLabel("→")
        arrow.setStyleSheet("font-weight: bold;")
        self.lang_to_combo = QComboBox()
        self.lang_to_combo.addItems(list(LANG_MAP.keys()))
        self.lang_to_combo.setCurrentText("简体中文")
        self.lang_to_combo.setAccessibleName("目标语言")
        lang_row.addWidget(self.lang_from_combo, 1)
        lang_row.addWidget(arrow)
        lang_row.addWidget(self.lang_to_combo, 1)
        form.addLayout(lang_row)

        # ── 页面 ──
        po_row = QHBoxLayout()
        po_row.setSpacing(4)
        self.page_combo = QComboBox()
        self.page_combo.addItems(list(PAGE_OPTIONS.keys()))
        self.page_combo.setAccessibleName("翻译页码范围")
        self.page_combo.currentTextChanged.connect(
            lambda t: self.custom_page_edit.setVisible(t == "自定义"))
        lab_page = QLabel("页面")
        lab_page.setObjectName("Hint")
        po_row.addWidget(lab_page)
        po_row.addWidget(self.page_combo, 1)
        form.addLayout(po_row)

        self.custom_page_edit = QLineEdit()
        self.custom_page_edit.setPlaceholderText("例如 1-5, 8, 10-12")
        self.custom_page_edit.setVisible(False)
        self.custom_page_edit.setAccessibleName("自定义页码范围")
        form.addWidget(self.custom_page_edit)

        # 下拉框允许收缩，长文案不会把面板撑破
        for cb in (self.lang_from_combo, self.lang_to_combo, self.page_combo):
            cb.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(3)

        # ── 高级选项（默认收起，勾选后展开）──
        adv = QGroupBox("高级选项")
        adv.setCheckable(True)
        adv.setChecked(False)
        self.advanced_group = adv
        al = QVBoxLayout(adv)
        al.setSpacing(4)

        row = QHBoxLayout()
        self.auto_open_check = QCheckBox("翻译完自动打开")
        self.auto_open_check.setChecked(True)
        row.addWidget(self.auto_open_check)
        row.addStretch()
        row.addWidget(QLabel("线程"))
        self.threads_spin = QSpinBox()
        self.threads_spin.setRange(1, 16)
        self.threads_spin.setValue(4)
        self.threads_spin.setFixedWidth(58)
        self.threads_spin.setAccessibleName("翻译线程数")
        row.addWidget(self.threads_spin)
        al.addLayout(row)

        self.skip_fonts_check = QCheckBox("跳过字体子集化")
        cache_row = QHBoxLayout()
        self.ignore_cache_check = QCheckBox("忽略缓存")
        cache_row.addWidget(self.ignore_cache_check)
        cache_row.addStretch()
        self.clear_cache_btn = QPushButton("清空缓存")
        self.clear_cache_btn.setObjectName("LinkBtn")
        self.clear_cache_btn.setToolTip("清空本机保存的翻译缓存")
        self.clear_cache_btn.clicked.connect(self.clear_cache)
        cache_row.addWidget(self.clear_cache_btn)
        al.addWidget(self.skip_fonts_check)
        al.addLayout(cache_row)

        # 分块（在一次解析/渲染流程中按页暂停，不再重复解析整篇）
        self.chunk_check = QCheckBox("分块翻译（大文件推荐）")
        al.addWidget(self.chunk_check)
        chunk_row = QHBoxLayout()
        chunk_row.addWidget(QLabel("每块"))
        self.chunk_size_spin = QSpinBox()
        self.chunk_size_spin.setRange(5, 200)
        self.chunk_size_spin.setValue(50)
        self.chunk_size_spin.setAccessibleName("每块页数")
        chunk_row.addWidget(self.chunk_size_spin)
        chunk_row.addWidget(QLabel("页，暂停"))
        self.chunk_delay_spin = QSpinBox()
        self.chunk_delay_spin.setRange(0, 120)
        self.chunk_delay_spin.setValue(10)
        self.chunk_delay_spin.setAccessibleName("分块暂停秒数")
        chunk_row.addWidget(self.chunk_delay_spin)
        chunk_row.addWidget(QLabel("秒"))
        chunk_row.addStretch()
        al.addLayout(chunk_row)
        self.chunk_check.toggled.connect(self.chunk_size_spin.setEnabled)
        self.chunk_check.toggled.connect(self.chunk_delay_spin.setEnabled)
        self.chunk_size_spin.setEnabled(False)
        self.chunk_delay_spin.setEnabled(False)

        # PDF 处理选项
        self.scan_mode_check = QCheckBox("扫描版 PDF（覆盖底图原文）")
        self.scan_mode_check.toggled.connect(
            lambda on: None if on else setattr(self, "_scan_auto", False))
        self.ocr_mode_check = QCheckBox("OCR 识别（纯图片扫描件）")
        self.translate_tables_check = QCheckBox("翻译表格内容（专利/报告）")
        self.translate_figures_check = QCheckBox("翻译图注文字")
        for cb in (self.scan_mode_check, self.ocr_mode_check,
                   self.translate_tables_check, self.translate_figures_check):
            al.addWidget(cb)

        vfont_row = QHBoxLayout()
        vfont_row.addWidget(QLabel("公式字体"))
        self.vfont_edit = QLineEdit()
        self.vfont_edit.setPlaceholderText("正则，可留空")
        self.vfont_edit.setAccessibleName("公式字体正则")
        vfont_row.addWidget(self.vfont_edit, 1)
        al.addLayout(vfont_row)

        # 提示词（内联，仅 AI 服务可用）
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setPlaceholderText("自定义提示词（可留空）。变量：$lang_in $lang_out $text")
        self.prompt_edit.setFixedHeight(64)
        self.prompt_edit.setAccessibleName("自定义提示词")
        prompt_head = QHBoxLayout()
        prompt_head.addWidget(QLabel("提示词"))
        prompt_head.addStretch()
        self.btn_prompt_import = QPushButton("导入")
        self.btn_prompt_import.setObjectName("LinkBtn")
        self.btn_prompt_import.clicked.connect(self._import_prompt)
        self.btn_prompt_export = QPushButton("导出")
        self.btn_prompt_export.setObjectName("LinkBtn")
        self.btn_prompt_export.clicked.connect(self._export_prompt)
        prompt_head.addWidget(self.btn_prompt_import)
        prompt_head.addWidget(self.btn_prompt_export)
        al.addLayout(prompt_head)
        al.addWidget(self.prompt_edit)

        # 术语库（内联，仅 AI 服务可用）
        self.glossary_edit = QTextEdit()
        self.glossary_edit.setPlaceholderText("每行一条：原文=译文\n例如：Transformer=变换器")
        self.glossary_edit.setFixedHeight(64)
        self.glossary_edit.setAccessibleName("术语库")
        gloss_head = QHBoxLayout()
        gloss_head.addWidget(QLabel("术语库"))
        self.auto_gloss_check = QCheckBox("自动提取术语")
        self.auto_gloss_check.setToolTip("翻译前先通读全文，自动整理术语对照表，让同一术语全文译法统一。\n仅对大模型服务有效。")
        gloss_head.addWidget(self.auto_gloss_check)
        gloss_head.addStretch()
        self.btn_glossary_import = QPushButton("导入")
        self.btn_glossary_import.setObjectName("LinkBtn")
        self.btn_glossary_import.clicked.connect(self._import_glossary)
        self.btn_glossary_export = QPushButton("导出")
        self.btn_glossary_export.setObjectName("LinkBtn")
        self.btn_glossary_export.clicked.connect(self._export_glossary)
        gloss_head.addWidget(self.btn_glossary_import)
        gloss_head.addWidget(self.btn_glossary_export)
        al.addLayout(gloss_head)
        al.addWidget(self.glossary_edit)

        self._bind_group_collapse(adv)
        form.addWidget(adv)
        form.addStretch()

        # ── 固定底部操作栏 ──
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 2, 0, 0)
        bl.setSpacing(4)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(4)
        self.translate_btn = QPushButton("开始翻译")
        self.translate_btn.setObjectName("translateBtn")
        self.translate_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.translate_btn.setAccessibleName("开始翻译")
        self.translate_btn.clicked.connect(self.start_translation)
        self.preview_first_btn = QPushButton("预览首页")
        self.preview_first_btn.setToolTip("只翻译第一页，快速预览效果")
        self.preview_first_btn.setAccessibleName("只翻译第一页预览效果")
        self.preview_first_btn.clicked.connect(self.preview_first_page)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setAccessibleName("取消翻译")
        self.cancel_btn.clicked.connect(self.cancel_translation)
        btn_row.addWidget(self.translate_btn, 2)
        btn_row.addWidget(self.preview_first_btn, 1)
        btn_row.addWidget(self.cancel_btn, 1)
        bl.addLayout(btn_row)

        self.status_label = QLabel("就绪")
        self.status_label.setObjectName("StatusLabel")
        self.status_label.setWordWrap(True)
        self.theme_btn = QPushButton("夜晚")
        self.theme_btn.setObjectName("LinkBtn")
        self.theme_btn.setCursor(Qt.PointingHandCursor)
        self.theme_btn.setToolTip("切换浅色 / 夜晚主题")
        self.theme_btn.setAccessibleName("切换浅色或夜晚主题")
        self.theme_btn.clicked.connect(self.theme_toggle_requested.emit)
        status_row = QHBoxLayout()
        status_row.setSpacing(4)
        status_row.addWidget(self.status_label, 1)
        status_row.addWidget(self.theme_btn, 0, Qt.AlignRight | Qt.AlignTop)
        bl.addLayout(status_row)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setObjectName("mainProgress")
        bl.addWidget(self.progress_bar)

        out_row = QHBoxLayout()
        out_row.setSpacing(4)
        self.open_output_btn = QPushButton("打开译文")
        self.open_output_btn.setEnabled(False)
        self.open_output_btn.setObjectName("primaryOut")
        self.open_output_btn.setAccessibleName("打开译文文件")
        self.open_output_btn.clicked.connect(self.open_output_file)
        self.open_folder_btn = QPushButton("文件夹")
        self.open_folder_btn.setAccessibleName("打开输出文件夹")
        self.open_folder_btn.clicked.connect(self.open_output_folder)
        for b in (self.open_output_btn, self.open_folder_btn):
            out_row.addWidget(b)
        bl.addLayout(out_row)
        left_layout.addWidget(bottom)

        root.addWidget(left)

        # ── 右侧预览 ──
        right = QWidget()
        right.setObjectName("rightPanel")
        rl = QVBoxLayout(right)
        rl.setContentsMargins(4, 10, 12, 6)
        self.preview = PDFPreviewWidget(self)
        self.preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)
        rl.addWidget(self.preview)
        self.preview.fullscreen_clicked.connect(self._toggle_preview_fullscreen)
        self.preview.pdf_dropped.connect(self.load_single_file)
        root.addWidget(right, 1)

    @staticmethod
    def _bind_group_collapse(group: QGroupBox):
        """可勾选分组：勾上展开，取消时隐藏子控件并去掉外框。"""
        def _apply(on):
            for child in group.findChildren(QWidget):
                if child.parent() is group:
                    child.setVisible(bool(on))
            group.setProperty("collapsed", "false" if on else "true")
            group.style().unpolish(group)
            group.style().polish(group)
        group.toggled.connect(_apply)
        _apply(group.isChecked())

    # ══════════════════════════════════════════════════════════
    #  文件（只支持从右侧拖入单个 PDF）
    # ══════════════════════════════════════════════════════════
    def load_single_file(self, path: str):
        """接收拖入的单个 PDF；若正在翻译则先取消，结束后切换到新文件。"""
        p = os.path.abspath(path)
        if not p.lower().endswith(".pdf") or not os.path.isfile(p):
            return
        if self.is_busy():
            if p == self.current_file:
                return
            self._pending_file = p
            self._show_status("正在取消当前任务并切换文件…")
            self.cancel_translation()
            return
        self._load_file_now(p)

    def _load_file_now(self, path: str):
        self._pending_file = None
        self.current_file = path
        self.page_count = None
        self._clear_outputs()
        self.status_label.setText("就绪")
        loaded = self.preview.load_pdf(path)
        if not loaded:
            self.status_label.setText("这个 PDF 打不开")
            return
        self._start_probe(path)

    def _start_probe(self, path: str):
        worker = _ProbeWorker(path, self)
        worker.probed.connect(self._on_probed)
        worker.finished.connect(lambda w=worker: self._retire_probe(w))
        self._probe_workers.append(worker)
        worker.start()

    def _retire_probe(self, worker):
        try:
            if worker in self._probe_workers:
                self._probe_workers.remove(worker)
            worker.deleteLater()
        except Exception:
            pass

    def _on_probed(self, path: str, page_count: int, text_pages: int, image_text_pages: int):
        if path != self.current_file or page_count < 0 or self.is_busy():
            return
        self.page_count = page_count
        n_check = min(5, page_count)
        if n_check and text_pages == 0:
            if not self.ocr_mode_check.isChecked():
                self.ocr_mode_check.setChecked(True)
                self.status_label.setText("检测到纯扫描件，已自动开启 OCR")
        elif n_check and image_text_pages >= n_check * 0.6:
            if not self.scan_mode_check.isChecked():
                self.scan_mode_check.setChecked(True)
                self._scan_auto = True
                self.status_label.setText("检测到扫描版 PDF，已自动勾选「扫描版 PDF」避免重影")
        elif getattr(self, "_scan_auto", False):
            self.scan_mode_check.setChecked(False)
            self._scan_auto = False
        if page_count > 50 and not self.chunk_check.isChecked():
            self.chunk_check.setChecked(True)
            self.status_label.setText(f"共 {page_count} 页，已自动开启分块翻译")

    # ══════════════════════════════════════════════════════════
    #  服务配置交互（面板信号）
    # ══════════════════════════════════════════════════════════
    def _on_service_config_changed(self):
        self._update_ai_controls()
        self.save_current_config()

    def _update_ai_controls(self):
        ai = self.service_panel.current_service() == "AI"
        busy = self.is_busy()
        enabled = ai and not busy
        for w in (
            self.prompt_edit, self.btn_prompt_import, self.btn_prompt_export,
            self.glossary_edit, self.auto_gloss_check,
            self.btn_glossary_import, self.btn_glossary_export,
        ):
            w.setEnabled(enabled)
        tip = "" if ai else "仅 AI 服务生效"
        self.prompt_edit.setToolTip(tip)
        self.glossary_edit.setToolTip(tip)
        self.auto_gloss_check.setToolTip(
            ("翻译前先通读全文，自动整理术语对照表，让同一术语全文译法统一。\n仅对大模型服务有效。"
             if ai else tip)
        )

    def _toggle_preview_fullscreen(self):
        """预览全屏：隐藏左栏参数面板、窗口全屏；再点一次恢复。"""
        win = self.window()
        if self._preview_fullscreen:
            self._preview_fullscreen = False
            self._left_panel.show()
            self.preview.fullscreen_btn.setText("全屏")
            win.showNormal()
        else:
            self._preview_fullscreen = True
            self._left_panel.hide()
            self.preview.fullscreen_btn.setText("退出全屏")
            win.showFullScreen()

    def clear_cache(self):
        if self.is_busy() or self.service_panel.is_testing():
            QMessageBox.information(self, "提示", "翻译或连接测试进行中，暂时不能清空缓存")
            return
        try:
            from pdf2zh.cache import clear_cache
            ok = clear_cache()
        except Exception as e:
            ok = False
            logger.warning("清空缓存失败：%s", e)
        if ok:
            QMessageBox.information(self, "缓存", "翻译缓存已清空")
        else:
            QMessageBox.warning(self, "缓存", "清空缓存失败，请稍后重试")

    # ══════════════════════════════════════════════════════════
    #  配置读写
    # ══════════════════════════════════════════════════════════
    def load_saved_config(self):
        self._loading_config = True
        try:
            cfg = UserConfigManager.load_config() or {}
            for combo, key in ((self.lang_from_combo, "lang_from"), (self.lang_to_combo, "lang_to"),
                               (self.page_combo, "page_range")):
                val = cfg.get(key)
                if val:
                    idx = combo.findText(val)
                    if idx >= 0:
                        combo.setCurrentIndex(idx)
            service = SERVICE_ALIASES.get(cfg.get("service", ""), cfg.get("service", ""))
            if service not in SERVICES:
                service = self.service_panel.current_service()
            self.service_panel.set_service(service)

            self.threads_spin.setValue(int(cfg.get("threads", 4) or 4))
            self.skip_fonts_check.setChecked(bool(cfg.get("skip_subset_fonts", False)))
            self.ignore_cache_check.setChecked(bool(cfg.get("ignore_cache", False)))
            self.auto_gloss_check.setChecked(bool(cfg.get("auto_glossary", False)))
            self.vfont_edit.setText(str(cfg.get("vfont", "") or ""))
            self.prompt_edit.setPlainText(str(cfg.get("prompt", "") or ""))
            self.glossary_edit.setPlainText(str(cfg.get("glossary", "") or ""))
            self.auto_open_check.setChecked(bool(cfg.get("auto_open", True)))
            self.chunk_check.setChecked(bool(cfg.get("chunk_enabled", False)))
            self.chunk_size_spin.setValue(int(cfg.get("chunk_size", 50) or 50))
            self.chunk_delay_spin.setValue(int(cfg.get("chunk_delay", 10) or 0))
            self.scan_mode_check.setChecked(bool(cfg.get("scan_mode", False)))
            self.ocr_mode_check.setChecked(bool(cfg.get("ocr_mode", False)))
            self.translate_tables_check.setChecked(bool(cfg.get("translate_tables", False)))
            self.translate_figures_check.setChecked(bool(cfg.get("translate_figures", False)))
            self.custom_page_edit.setVisible(self.page_combo.currentText() == "自定义")
        finally:
            self._loading_config = False

    def save_current_config(self):
        """把当前选项和当前服务的 API 字段合并写回配置（不整份覆盖）。"""
        if getattr(self, "_loading_config", False):
            return
        api_inputs = self.service_panel.api_inputs()

        def _mutate(cfg: dict):
            api_configs = dict(cfg.get("api_configs") or {})
            for env_name, edit in api_inputs.items():
                value = edit.text().strip()
                if value:
                    api_configs[env_name] = UserConfigManager.encode_sensitive(value)
                else:
                    api_configs.pop(env_name, None)
            cfg.update({
                "service": self.service_panel.current_service(),
                "lang_from": self.lang_from_combo.currentText(),
                "lang_to": self.lang_to_combo.currentText(),
                "page_range": self.page_combo.currentText(),
                "threads": self.threads_spin.value(),
                "skip_subset_fonts": self.skip_fonts_check.isChecked(),
                "auto_glossary": self.auto_gloss_check.isChecked(),
                "ignore_cache": self.ignore_cache_check.isChecked(),
                "vfont": self.vfont_edit.text(),
                "prompt": self.prompt_edit.toPlainText(),
                "glossary": self.glossary_edit.toPlainText(),
                "auto_open": self.auto_open_check.isChecked(),
                "chunk_enabled": self.chunk_check.isChecked(),
                "chunk_size": self.chunk_size_spin.value(),
                "chunk_delay": self.chunk_delay_spin.value(),
                "scan_mode": self.scan_mode_check.isChecked(),
                "ocr_mode": self.ocr_mode_check.isChecked(),
                "translate_tables": self.translate_tables_check.isChecked(),
                "translate_figures": self.translate_figures_check.isChecked(),
                "api_configs": api_configs,
            })
            cfg.pop("output_mode", None)
            return cfg

        UserConfigManager.update_config(_mutate)

    def _schedule_save(self):
        if not self._loading_config:
            self._save_timer.start()

    def connect_auto_save(self):
        self.service_panel.config_changed.connect(self._on_service_config_changed)
        for w in (self.lang_from_combo, self.lang_to_combo, self.page_combo):
            w.currentTextChanged.connect(self.save_current_config)
        for w in (self.skip_fonts_check, self.ignore_cache_check, self.auto_gloss_check,
                  self.auto_open_check, self.chunk_check, self.scan_mode_check,
                  self.ocr_mode_check, self.translate_tables_check, self.translate_figures_check):
            w.toggled.connect(self.save_current_config)
        for w in (self.threads_spin, self.chunk_size_spin, self.chunk_delay_spin):
            w.valueChanged.connect(self.save_current_config)
        for w in (self.prompt_edit, self.glossary_edit):
            w.textChanged.connect(self._schedule_save)
        self.custom_page_edit.textChanged.connect(self._schedule_save)

    # ══════════════════════════════════════════════════════════
    #  提示词 / 术语库 导入导出
    # ══════════════════════════════════════════════════════════
    @staticmethod
    def _read_text_import(path: str) -> str:
        if os.path.islink(path):
            raise ValueError("不支持导入符号链接文件")
        try:
            size = os.path.getsize(path)
        except OSError as e:
            raise ValueError(f"无法读取文件信息：{e}") from e
        if size > MAX_TEXT_IMPORT_BYTES:
            raise ValueError(f"文件过大（{size / 1024:.0f} KB），上限 1 MB")
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                return f.read(MAX_TEXT_IMPORT_BYTES + 1)
        except UnicodeDecodeError as e:
            raise ValueError("文件编码无法识别，请使用 UTF-8 文本") from e
        except OSError as e:
            raise ValueError(f"无法读取文件：{e}") from e

    def _write_text_export(self, path: str, text: str, title: str) -> bool:
        if os.path.exists(path):
            reply = QMessageBox.question(
                self, title, f"文件已存在，是否覆盖？\n{path}",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                return False
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
            return True
        except OSError as e:
            QMessageBox.warning(self, "导出失败", f"无法写入文件：{e}")
            return False

    def _import_prompt(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入提示词", "", "文本文件 (*.txt)")
        if not path:
            return
        try:
            self.prompt_edit.setPlainText(self._read_text_import(path))
            self.save_current_config()
        except Exception as e:
            QMessageBox.warning(self, "导入失败", str(e))

    def _export_prompt(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出提示词", "prompt.txt", "文本文件 (*.txt)")
        if path:
            self._write_text_export(path, self.prompt_edit.toPlainText(), "导出提示词")

    def _import_glossary(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入术语库", "", "术语文件 (*.txt *.csv)")
        if not path:
            return
        try:
            normalized = normalize_glossary_import(self._read_text_import(path))
            self.glossary_edit.setPlainText(normalized)
            self.save_current_config()
            count = len(parse_glossary_text(normalized))
            if count:
                self.status_label.setText(f"已导入术语 {count} 条")
        except Exception as e:
            QMessageBox.warning(self, "导入失败", str(e))

    def _export_glossary(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出术语库", "glossary.txt", "文本文件 (*.txt)")
        if path:
            self._write_text_export(path, self.glossary_edit.toPlainText(), "导出术语库")

    def _parse_glossary(self) -> dict:
        return parse_glossary_text(self.glossary_edit.toPlainText())

    # ══════════════════════════════════════════════════════════
    #  页码
    # ══════════════════════════════════════════════════════════
    def _get_page_count(self) -> int:
        if self.page_count is not None:
            return self.page_count
        doc = fitz.open(self.current_file)
        try:
            self.page_count = doc.page_count
            return self.page_count
        finally:
            doc.close()

    def get_selected_pages(self, preview_only: bool = False):
        if preview_only:
            return [0]
        choice = PAGE_OPTIONS.get(self.page_combo.currentText())
        if choice == "custom":
            text = self.custom_page_edit.text().strip()
            if not text:
                raise ValueError("请填写自定义页码范围，例如 1-5, 8")
            return parse_page_range(text, self._get_page_count())
        if choice is None:
            return None
        count = self._get_page_count()
        pages = [p for p in choice if p < count]
        if not pages:
            raise ValueError("所选页码超出 PDF 页数范围")
        return pages

    # ══════════════════════════════════════════════════════════
    #  状态机 / 翻译
    # ══════════════════════════════════════════════════════════
    def is_busy(self) -> bool:
        return self._state != _PageState.IDLE

    def _set_state(self, state: _PageState):
        self._state = state
        busy = state != _PageState.IDLE
        if not busy:
            self._elapsed_timer.stop()
            self._started_at = None
            self._status_base = ""
        self.translate_btn.setEnabled(state == _PageState.IDLE)
        self.preview_first_btn.setEnabled(state == _PageState.IDLE)
        self.cancel_btn.setEnabled(state == _PageState.BUSY)
        self.clear_cache_btn.setEnabled(not busy)
        self.service_panel.set_busy(busy)
        self._update_ai_controls()
        mono = self.output_paths.get("mono")
        self.open_output_btn.setEnabled((not busy) and bool(mono and os.path.exists(mono)))

    def _tick_elapsed(self):
        if not self.is_busy() or self._started_at is None:
            return
        elapsed = max(0, int(time.monotonic() - self._started_at))
        mm, ss = divmod(elapsed, 60)
        base = self._status_base or "翻译中…"
        self.status_label.setText(f"{base} · 已用 {mm}:{ss:02d}")

    def _show_status(self, message: str):
        self._status_base = message
        self._tick_elapsed()
        if not self.is_busy():
            self.status_label.setText(message)

    def _set_progress_done(self, done: bool):
        self.progress_bar.setProperty("done", bool(done))
        self.progress_bar.style().unpolish(self.progress_bar)
        self.progress_bar.style().polish(self.progress_bar)

    def preview_first_page(self):
        if self.is_busy():
            return
        if not self.current_file:
            QMessageBox.warning(self, "提示", "请先将单个 PDF 拖到右侧预览区")
            return
        # 只作用于本次任务，不改写用户保存的页面选择
        self.start_translation(preview_only=True)

    def start_translation(self, preview_only: bool = False):
        if self.is_busy():
            return
        if not self.current_file:
            QMessageBox.warning(self, "提示", "请先将单个 PDF 拖到右侧预览区")
            return

        service = self.service_panel.current_service()
        cls_name = self.service_panel.current_translator_class_name()
        tr_cls = get_translator_class(cls_name)
        if not tr_cls:
            QMessageBox.warning(self, "提示", f"无法加载翻译器：{cls_name}")
            return

        problems = list(self.service_panel.validate_envs())
        if self.lang_from_combo.currentText() == self.lang_to_combo.currentText():
            problems.append("源语言和目标语言相同")
        vfont_text = self.vfont_edit.text().strip()
        if vfont_text:
            if len(vfont_text) > 200:
                problems.append("公式字体正则过长（最多 200 个字符）")
            else:
                try:
                    re.compile(vfont_text)
                except re.error as e:
                    problems.append(f"公式字体正则无效：{e}")
        ai = service == "AI"
        prompt_text = self.prompt_edit.toPlainText().strip() if ai else ""
        prompt_template = None
        if prompt_text:
            try:
                prompt_template = Template(prompt_text)
                # 用实际占位符试渲染一遍：捕获孤立 $、非法占位符以及未知变量
                prompt_template.substitute(lang_in="", lang_out="", text="")
            except (ValueError, KeyError) as e:
                problems.append(f"提示词模板无效：{e}")
                prompt_template = None
        pages = None
        try:
            pages = self.get_selected_pages(preview_only=preview_only)
        except Exception as e:
            problems.append(str(e))
        try:
            doc = fitz.open(self.current_file)
            try:
                self.page_count = doc.page_count
                if doc.is_encrypted:
                    problems.append("PDF 文件已加密，无法翻译")
            finally:
                doc.close()
        except Exception:
            problems.append("PDF 文件可能已损坏")
        if problems:
            QMessageBox.warning(self, "翻译前检查", "发现以下问题：\n\n" + "\n".join(f"  · {p}" for p in problems))
            return

        self.save_current_config()
        self._save_timer.stop()

        params = {
            "translator": tr_cls,
            "lang_from": LANG_MAP[self.lang_from_combo.currentText()],
            "lang_to": LANG_MAP[self.lang_to_combo.currentText()],
            "pages": pages,
            "threads": self.threads_spin.value(),
            "envs": self.service_panel.collect_envs() if ai else {},
            "prompt": prompt_template,
            "skip_subset_fonts": self.skip_fonts_check.isChecked(),
            "auto_glossary": bool(ai and self.auto_gloss_check.isChecked()),
            "ignore_cache": self.ignore_cache_check.isChecked(),
            "vfont": vfont_text,
            "chunk_enabled": self.chunk_check.isChecked(),
            "chunk_size": self.chunk_size_spin.value(),
            "chunk_delay": self.chunk_delay_spin.value(),
            "scan_mode": self.scan_mode_check.isChecked(),
            "translate_tables": self.translate_tables_check.isChecked(),
            "translate_figures": self.translate_figures_check.isChecked(),
            "ocr_mode": self.ocr_mode_check.isChecked(),
            "glossary": self._parse_glossary() if ai else {},
            "output_dir": str(app_paths.output_dir()),
        }

        self._clear_outputs()
        self._set_state(_PageState.BUSY)
        self._set_progress_done(False)
        self.progress_bar.setValue(0)

        params["file_path"] = self.current_file
        self._started_at = time.monotonic()
        self._status_base = "正在准备翻译…"
        self.status_label.setText("正在准备翻译…")
        self._elapsed_timer.start()
        self.worker = TranslateWorker(params, self)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(self._on_finished)
        self.worker.canceled.connect(self._on_canceled)
        self.worker.error.connect(self._on_error)
        self.worker.start()

    def cancel_translation(self):
        if self._state == _PageState.BUSY and self.worker is not None and self.worker.isRunning():
            self._set_state(_PageState.CANCELING)
            self.worker.cancel()
            self._show_status("正在取消当前任务并切换文件…" if self._pending_file else "正在取消…")
        elif self._state == _PageState.CANCELING:
            pass

    def _retire_worker(self):
        worker = self.worker
        self.worker = None
        if worker is None:
            return
        try:
            if worker.isRunning():
                worker.wait(2000)
            if worker.isRunning():
                logger.warning("翻译线程未及时退出，强制结束")
                worker.terminate()
                worker.wait(1000)
            worker.deleteLater()
        except Exception:
            pass

    def _on_progress(self, percent: int, desc: str):
        self.progress_bar.setValue(max(0, min(100, int(percent))))
        if desc:
            self._show_status(desc)

    def _clear_outputs(self):
        self.output_paths = {}
        self.open_output_btn.setEnabled(False)
        self.progress_bar.setValue(0)
        self._set_progress_done(False)

    def _show_outputs(self, result: dict):
        self.output_paths = dict(result or {})
        p = self.output_paths.get("mono")
        self.open_output_btn.setEnabled(bool(p and os.path.exists(p)))

    def _load_pending_file_if_any(self) -> bool:
        pending = self._pending_file
        if pending:
            self._pending_file = None
            self._load_file_now(pending)
            return True
        return False

    def _on_finished(self, result: dict):
        self._retire_worker()
        self._set_state(_PageState.IDLE)
        if self._load_pending_file_if_any():
            return
        self._set_progress_done(True)
        self.progress_bar.setValue(100)
        self.status_label.setText("翻译完成")
        self._show_outputs(result)
        p = (result or {}).get("mono")
        if p and os.path.exists(p):
            # 右栏直接预览译文；原文件仍保存在 current_file，可继续重新翻译
            self.preview.load_pdf(p)
        if self.auto_open_check.isChecked():
            if p and os.path.exists(p):
                QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def _on_canceled(self):
        self._retire_worker()
        self._set_state(_PageState.IDLE)
        if self._load_pending_file_if_any():
            return
        self._set_progress_done(False)
        self.status_label.setText("已取消")

    def _on_error(self, msg: str):
        self._retire_worker()
        self._set_state(_PageState.IDLE)
        if self._load_pending_file_if_any():
            logger.info("旧任务报错（用户已切换文件）：%s", msg)
            return
        self.status_label.setText("翻译失败")
        QMessageBox.critical(self, "翻译失败", str(msg))

    # ══════════════════════════════════════════════════════════
    #  输出
    # ══════════════════════════════════════════════════════════
    def open_output_file(self):
        p = self.output_paths.get("mono")
        if p and os.path.exists(p):
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            QMessageBox.information(self, "提示", "还没有生成译文")

    def open_output_folder(self):
        mono = self.output_paths.get("mono")
        if mono and os.path.exists(mono):
            folder = os.path.dirname(os.path.abspath(mono))
        else:
            folder = str(app_paths.output_dir())
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def shutdown(self):
        try:
            self._save_timer.stop()
            self.save_current_config()
        except Exception:
            pass
        try:
            worker = self.worker
            if worker is not None and worker.isRunning():
                worker.cancel()
                if not worker.wait(8000):
                    logger.warning("翻译线程退出超时，尝试强制结束")
                    worker.terminate()
                    worker.wait(1500)
            self.worker = None
        except Exception:
            pass
        for worker in list(self._probe_workers):
            try:
                if worker.isRunning():
                    if not worker.wait(1000):
                        worker.terminate()
                        worker.wait(500)
            except Exception:
                pass
        self._probe_workers.clear()
        try:
            self.service_panel.shutdown()
        except Exception:
            pass
        try:
            self.preview.shutdown()
        except Exception:
            pass