# -*- coding: utf-8 -*-
"""翻译页：左侧参数面板 + 右侧 PDF 预览。

- 翻译服务的密钥/地址/模型直接内联在服务下拉框下方，不再弹独立小窗
- 只保留 3 个服务：Bing / Google / AI（AI 就是 OpenAI 兼容接口，需要 API 地址、密钥、模型）
- 没有任何快捷键
"""
import os
from string import Template

import fitz
from PyQt5.QtCore import Qt, QUrl, QThread, pyqtSignal
from PyQt5.QtGui import QDesktopServices
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QComboBox, QLineEdit,
    QFileDialog, QProgressBar, QTextEdit, QGroupBox, QCheckBox, QSpinBox,
    QMessageBox, QFrame, QScrollArea, QSizePolicy, QListWidget, QAbstractItemView,
)

from ui.config import UserConfigManager
from ui.translate_worker import (
    TranslateWorker, BatchTranslateWorker, get_translator_class, parse_page_range,
    OUTPUT_MODES,
)
from ui.pages.preview import PDFPreviewWidget

# 翻译服务（显示名 → (翻译器类名, 说明)）。只有 Bing、Google、AI（AI = OpenAI 兼容接口）。
SERVICES = {
    "Bing": ("BingTranslator", "免费，国内可直连"),
    "Google": ("GoogleTranslator", "免费，需要能访问 Google"),
    "AI": ("OpenAIlikedTranslator", "OpenAI 兼容接口，填 API 地址、密钥、模型"),
}

# 旧配置里的服务名 → 现在的名字（升级后不丢服务选择）
SERVICE_ALIASES = {
    "OpenAI 兼容格式": "AI",
    "DeepSeek": "AI",
    "OpenAI": "AI",
    "Gemini": "AI",
}

# 各服务需要用户填写的字段（env 名 → 占位提示），顺序即界面从上到下的顺序。
# 直接写在这里，启动时不用为了读 translator 类的 envs 属性去 import 整个 translator/openai（实测 ~3 秒）。
SERVICE_ENVS = {
    "Bing": {},
    "Google": {},
    "AI": {
        "OPENAILIKED_BASE_URL": "https://…/v1",
        "OPENAILIKED_API_KEY": "",
        "OPENAILIKED_MODEL": "例如 deepseek-chat、gpt-4o-mini",
    },
}

LANG_MAP = {
    "自动识别": "auto", "简体中文": "zh", "繁体中文": "zh-TW", "English": "en",
    "Japanese": "ja", "Korean": "ko", "French": "fr", "German": "de", "Russian": "ru",
    "Spanish": "es", "Italian": "it", "Portuguese": "pt", "Arabic": "ar",
    "Turkish": "tr", "Thai": "th", "Vietnamese": "vi", "Indonesian": "id",
    "Malay": "ms", "Hindi": "hi", "Dutch": "nl", "Polish": "pl", "Swedish": "sv",
}

PAGE_OPTIONS = {
    "全部页面": None,
    "仅首页": [0],
    "前5页": list(range(5)),
    "自定义": "custom",
}

# 左侧参数面板固定宽度（逻辑像素）
PANEL_WIDTH = 320


def _friendly_env(env_name: str) -> str:
    if env_name.endswith("_API_KEY"):
        return "API 密钥"
    if env_name.endswith("_BASE_URL"):
        return "API 地址"
    if env_name.endswith("_MODEL"):
        return "模型"
    return env_name


class _TestConnWorker(QThread):
    done = pyqtSignal(bool, str)

    def __init__(self, translator_class, envs, parent=None):
        super().__init__(parent)
        self._cls = translator_class
        self._envs = envs

    def run(self):
        try:
            tr = self._cls(lang_in="en", lang_out="zh", model="", envs=self._envs)
            out = tr.translate("hello")
            if out and str(out).strip():
                self.done.emit(True, f'连接成功："hello" → "{str(out).strip()[:40]}"')
            else:
                self.done.emit(False, "服务返回了空结果，请检查配置")
        except Exception as e:
            self.done.emit(False, f"无法连接：{type(e).__name__}: {str(e)[:200]}")


class TranslatePage(QWidget):
    """翻译页。"""

    theme_toggle_requested = pyqtSignal()
    _preview_fullscreen = False

    def __init__(self, parent=None):
        super().__init__(parent)
        self.batch_files = []
        self.current_file = ""
        self.worker = None
        self.batch_worker = None
        self._test_worker = None
        self._api_inputs = {}       # env 名 → QLineEdit
        self._scan_auto = False
        self.output_paths = {}
        self._batch_outputs = []
        self._batch_errors = {}
        self.setup_ui()
        self.load_saved_config()
        self.connect_auto_save()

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

        # ── 文件 ──
        file_row = QHBoxLayout()
        file_row.setSpacing(4)
        self.browse_btn = QPushButton("选择文件")
        self.browse_btn.clicked.connect(self.browse_file)
        self.browse_folder_btn = QPushButton("文件夹")
        self.browse_folder_btn.setToolTip("添加文件夹里的全部 PDF")
        self.browse_folder_btn.clicked.connect(self.add_batch_folder)
        self.clear_files_btn = QPushButton("清空")
        self.clear_files_btn.clicked.connect(self.clear_files)
        self.file_count_label = QLabel("拖入 PDF 或点击选择")
        self.file_count_label.setObjectName("Hint")
        file_row.addWidget(self.browse_btn)
        file_row.addWidget(self.browse_folder_btn)
        file_row.addWidget(self.clear_files_btn)
        file_row.addWidget(self.file_count_label, 1)
        form.addLayout(file_row)

        self.file_list = QListWidget()
        self.file_list.setSelectionMode(QAbstractItemView.SingleSelection)
        self.file_list.setMaximumHeight(88)
        self.file_list.setVisible(False)
        self.file_list.currentRowChanged.connect(self._on_file_row_changed)
        form.addWidget(self.file_list)

        # ── 翻译服务 ──
        svc_row = QHBoxLayout()
        svc_row.setSpacing(4)
        self.service_combo = QComboBox()
        self.service_combo.addItems(list(SERVICES.keys()))
        self.service_combo.currentTextChanged.connect(self._on_service_changed)
        self.test_conn_btn = QPushButton("测试")
        self.test_conn_btn.setToolTip("用「hello」试翻一次，检查配置是否可用")
        self.test_conn_btn.clicked.connect(self.test_connection)
        svc_row.addWidget(self.service_combo, 1)
        svc_row.addWidget(self.test_conn_btn)
        form.addLayout(svc_row)

        self.service_hint = QLabel("")
        self.service_hint.setObjectName("Hint")
        self.service_hint.setWordWrap(True)
        form.addWidget(self.service_hint)

        # 内联服务配置区（取代原来的独立 API 小窗）
        self.api_panel = QWidget()
        self.api_layout = QVBoxLayout(self.api_panel)
        self.api_layout.setContentsMargins(0, 0, 4, 0)
        self.api_layout.setSpacing(4)
        form.addWidget(self.api_panel)

        # ── 语言 ──
        lang_row = QHBoxLayout()
        lang_row.setSpacing(4)
        self.lang_from_combo = QComboBox()
        self.lang_from_combo.addItems(list(LANG_MAP.keys()))
        self.lang_from_combo.setCurrentText("English")
        arrow = QLabel("→")
        arrow.setStyleSheet("font-weight: bold;")
        self.lang_to_combo = QComboBox()
        self.lang_to_combo.addItems(list(LANG_MAP.keys()))
        self.lang_to_combo.setCurrentText("简体中文")
        lang_row.addWidget(self.lang_from_combo, 1)
        lang_row.addWidget(arrow)
        lang_row.addWidget(self.lang_to_combo, 1)
        form.addLayout(lang_row)

        # ── 页面 + 输出 ──
        po_row = QHBoxLayout()
        po_row.setSpacing(4)
        self.page_combo = QComboBox()
        self.page_combo.addItems(list(PAGE_OPTIONS.keys()))
        self.page_combo.currentTextChanged.connect(
            lambda t: self.custom_page_edit.setVisible(t == "自定义"))
        self.output_mode_combo = QComboBox()
        self.output_mode_combo.addItems(list(OUTPUT_MODES.keys()))
        self.output_mode_combo.setCurrentText("双语并排")
        lab_page = QLabel("页面")
        lab_page.setObjectName("Hint")
        lab_out = QLabel("输出")
        lab_out.setObjectName("Hint")
        po_row.addWidget(lab_page)
        po_row.addWidget(self.page_combo, 1)
        po_row.addWidget(lab_out)
        po_row.addWidget(self.output_mode_combo, 1)
        form.addLayout(po_row)

        self.custom_page_edit = QLineEdit()
        self.custom_page_edit.setPlaceholderText("例如 1-5, 8, 10-12")
        self.custom_page_edit.setVisible(False)
        form.addWidget(self.custom_page_edit)

        # 下拉框允许收缩，长文案不会把面板撑破
        for cb in (self.service_combo, self.lang_from_combo, self.lang_to_combo,
                   self.page_combo, self.output_mode_combo):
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
        row.addWidget(self.threads_spin)
        al.addLayout(row)

        self.skip_fonts_check = QCheckBox("跳过字体子集化")
        self.ignore_cache_check = QCheckBox("忽略缓存")
        al.addWidget(self.skip_fonts_check)
        al.addWidget(self.ignore_cache_check)

        # 分块
        self.chunk_check = QCheckBox("分块翻译（大文件推荐）")
        al.addWidget(self.chunk_check)
        chunk_row = QHBoxLayout()
        chunk_row.addWidget(QLabel("每块"))
        self.chunk_size_spin = QSpinBox()
        self.chunk_size_spin.setRange(5, 200)
        self.chunk_size_spin.setValue(50)
        chunk_row.addWidget(self.chunk_size_spin)
        chunk_row.addWidget(QLabel("页，暂停"))
        self.chunk_delay_spin = QSpinBox()
        self.chunk_delay_spin.setRange(0, 120)
        self.chunk_delay_spin.setValue(10)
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
        vfont_row.addWidget(self.vfont_edit, 1)
        al.addLayout(vfont_row)

        # 提示词（内联）
        self.prompt_edit = QTextEdit()
        self.prompt_edit.setPlaceholderText("自定义提示词（可留空）。变量：$lang_in $lang_out $text")
        self.prompt_edit.setFixedHeight(64)
        prompt_head = QHBoxLayout()
        prompt_head.addWidget(QLabel("提示词"))
        prompt_head.addStretch()
        btn_p_imp = QPushButton("导入")
        btn_p_imp.setObjectName("LinkBtn")
        btn_p_imp.clicked.connect(self._import_prompt)
        btn_p_exp = QPushButton("导出")
        btn_p_exp.setObjectName("LinkBtn")
        btn_p_exp.clicked.connect(self._export_prompt)
        prompt_head.addWidget(btn_p_imp)
        prompt_head.addWidget(btn_p_exp)
        al.addLayout(prompt_head)
        al.addWidget(self.prompt_edit)

        # 术语库（内联）
        self.glossary_edit = QTextEdit()
        self.glossary_edit.setPlaceholderText("每行一条：原文=译文\n例如：Transformer=变换器")
        self.glossary_edit.setFixedHeight(64)
        gloss_head = QHBoxLayout()
        gloss_head.addWidget(QLabel("术语库"))
        self.auto_gloss_check = QCheckBox("自动提取术语")
        self.auto_gloss_check.setToolTip("翻译前先通读全文，自动整理术语对照表，让同一术语全文译法统一。\n仅对大模型服务有效。")
        gloss_head.addWidget(self.auto_gloss_check)
        gloss_head.addStretch()
        btn_g_imp = QPushButton("导入")
        btn_g_imp.setObjectName("LinkBtn")
        btn_g_imp.clicked.connect(self._import_glossary)
        btn_g_exp = QPushButton("导出")
        btn_g_exp.setObjectName("LinkBtn")
        btn_g_exp.clicked.connect(self._export_glossary)
        gloss_head.addWidget(btn_g_imp)
        gloss_head.addWidget(btn_g_exp)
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
        self.translate_btn.clicked.connect(self.start_translation)
        self.preview_first_btn = QPushButton("预览首页")
        self.preview_first_btn.setToolTip("只翻译第一页，快速预览效果")
        self.preview_first_btn.clicked.connect(self.preview_first_page)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.setEnabled(False)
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
        self.mono_btn = QPushButton("单语版")
        self.mono_btn.setEnabled(False)
        self.mono_btn.clicked.connect(lambda: self.open_output_file("mono"))
        self.dual_btn = QPushButton("双语版")
        self.dual_btn.setEnabled(False)
        self.dual_btn.clicked.connect(lambda: self.open_output_file("dual"))
        self.side_by_side_btn = QPushButton("并排版")
        self.side_by_side_btn.setEnabled(False)
        self.side_by_side_btn.setObjectName("primaryOut")
        self.side_by_side_btn.clicked.connect(lambda: self.open_output_file("side_by_side"))
        self.open_folder_btn = QPushButton("文件夹")
        self.open_folder_btn.clicked.connect(self.open_output_folder)
        for b in (self.mono_btn, self.dual_btn, self.side_by_side_btn, self.open_folder_btn):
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
    #  文件
    # ══════════════════════════════════════════════════════════
    def add_files(self, paths):
        added = False
        for p in paths or []:
            p = os.path.abspath(p)
            if not p.lower().endswith(".pdf") or not os.path.isfile(p):
                continue
            if p not in self.batch_files:
                self.batch_files.append(p)
                self.file_list.addItem(os.path.basename(p))
                added = True
        if added:
            self._refresh_file_ui()
            if not self.current_file:
                self.file_list.setCurrentRow(0)
                self._select_file(0)
        return added

    def browse_file(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "选择 PDF 文件", "", "PDF 文件 (*.pdf)")
        if paths:
            self.add_files(paths)

    def add_batch_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择文件夹")
        if not folder:
            return
        found = []
        for root, _, files in os.walk(folder):
            for f in sorted(files):
                if f.lower().endswith(".pdf"):
                    found.append(os.path.join(root, f))
        if not found:
            QMessageBox.information(self, "提示", "这个文件夹里没有 PDF 文件")
            return
        self.add_files(found[:200])

    def clear_files(self):
        self.batch_files = []
        self.current_file = ""
        self.file_list.clear()
        self._refresh_file_ui()
        self.preview.clear()
        self._clear_outputs()

    def _refresh_file_ui(self):
        n = len(self.batch_files)
        self.file_list.setVisible(n > 1)
        self.clear_files_btn.setEnabled(n > 0)
        if n == 0:
            self.file_count_label.setText("拖入 PDF 或点击选择")
        elif n == 1:
            self.file_count_label.setText(os.path.basename(self.batch_files[0]))
        else:
            self.file_count_label.setText(f"已选 {n} 个文件")

    def _on_file_row_changed(self, row):
        if 0 <= row < len(self.batch_files):
            self._select_file(row)

    def _select_file(self, index):
        path = self.batch_files[index]
        if path == self.current_file:
            return
        self.current_file = path
        self._clear_outputs()
        self.preview.load_pdf(path)
        self._detect_pdf_info(path)
        self.status_label.setText("就绪")

    def _detect_pdf_info(self, file_path):
        """打开文件时探测：纯扫描件自动勾 OCR；整页大图+隐藏文字层的扫描版自动勾「扫描版 PDF」。"""
        try:
            doc = fitz.open(file_path)
            n_check = min(5, doc.page_count)
            text_pages = 0
            image_text_pages = 0
            for i in range(n_check):
                page = doc[i]
                if len((page.get_text() or "").strip()) > 30:
                    text_pages += 1
                try:
                    area = page.rect.width * page.rect.height
                    big = any((bb["bbox"][2] - bb["bbox"][0]) * (bb["bbox"][3] - bb["bbox"][1]) > area * 0.5
                              for bb in page.get_image_info()) if area > 0 else False
                    cont = page.read_contents() or b""
                    if big and (b" 3 Tr" in cont or b"\n3 Tr" in cont):
                        image_text_pages += 1
                except Exception:
                    pass
            page_count = doc.page_count
            doc.close()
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
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════
    #  服务配置（内联）
    # ══════════════════════════════════════════════════════════
    def _clear_layout(self, layout):
        while layout.count():
            it = layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
            elif it.layout():
                self._clear_layout(it.layout())

    def _on_service_changed(self, service_name: str):
        _, hint = SERVICES.get(service_name, ("", ""))
        self.service_hint.setText(hint)
        self._clear_layout(self.api_layout)
        self._api_inputs = {}

        envs_def = SERVICE_ENVS.get(service_name, {})
        if not envs_def:
            self.api_panel.setVisible(False)
            self.save_current_config()
            return
        self.api_panel.setVisible(True)

        for env_name, placeholder in envs_def.items():
            row = QHBoxLayout()
            row.setSpacing(4)
            lab = QLabel(_friendly_env(env_name))
            lab.setObjectName("Hint")
            lab.setFixedWidth(56)
            lab.setToolTip(env_name)
            edit = QLineEdit()
            edit.setPlaceholderText(placeholder)
            edit.setText(UserConfigManager.get_api_value(env_name, "") or "")
            if "KEY" in env_name.upper():
                edit.setEchoMode(QLineEdit.Password)
            edit.editingFinished.connect(self.save_current_config)
            row.addWidget(lab)
            row.addWidget(edit, 1)
            self.api_layout.addLayout(row)
            self._api_inputs[env_name] = edit

        tip = QLabel("API 地址、密钥、模型填完自动保存")
        tip.setObjectName("Hint")
        self.api_layout.addWidget(tip)

        self.save_current_config()

    def _collect_envs(self) -> dict:
        envs = {}
        for env_name, edit in self._api_inputs.items():
            value = edit.text().strip()
            if value:
                envs[env_name] = value
        return envs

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

    def test_connection(self):
        if self._test_worker is not None and self._test_worker.isRunning():
            return
        service = self.service_combo.currentText()
        cls_name = SERVICES.get(service, ("", ""))[0]
        tr_cls = get_translator_class(cls_name) if cls_name else None
        if not tr_cls:
            QMessageBox.warning(self, "提示", "无法加载这个翻译服务")
            return
        self.test_conn_btn.setText("测试中")
        self.test_conn_btn.setEnabled(False)
        self.save_current_config()

        def _done(ok, msg):
            self.test_conn_btn.setText("测试")
            self.test_conn_btn.setEnabled(True)
            if ok:
                QMessageBox.information(self, "连接成功", msg)
            else:
                QMessageBox.warning(self, "连接失败", msg)

        self._test_worker = _TestConnWorker(tr_cls, self._collect_envs(), self)
        self._test_worker.done.connect(_done)
        self._test_worker.start()

    # ══════════════════════════════════════════════════════════
    #  配置读写
    # ══════════════════════════════════════════════════════════
    def load_saved_config(self):
        cfg = UserConfigManager.load_config() or {}
        for combo, key in ((self.lang_from_combo, "lang_from"), (self.lang_to_combo, "lang_to"),
                           (self.page_combo, "page_range"), (self.output_mode_combo, "output_mode")):
            val = cfg.get(key)
            if val:
                idx = combo.findText(val)
                if idx >= 0:
                    combo.setCurrentIndex(idx)
        service = SERVICE_ALIASES.get(cfg.get("service", ""), cfg.get("service", ""))
        if service in SERVICES:
            self.service_combo.blockSignals(True)
            self.service_combo.setCurrentText(service)
            self.service_combo.blockSignals(False)
        self._on_service_changed(self.service_combo.currentText())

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

    def save_current_config(self):
        """把当前选项和当前服务的 API 字段合并写回配置（不整份覆盖）。"""
        cfg = UserConfigManager.load_config() or {}
        api_configs = dict(cfg.get("api_configs") or {})
        for env_name, edit in self._api_inputs.items():
            value = edit.text().strip()
            if value:
                api_configs[env_name] = UserConfigManager.encode_sensitive(value)
            else:
                api_configs.pop(env_name, None)
        cfg.update({
            "service": self.service_combo.currentText(),
            "lang_from": self.lang_from_combo.currentText(),
            "lang_to": self.lang_to_combo.currentText(),
            "page_range": self.page_combo.currentText(),
            "output_mode": self.output_mode_combo.currentText(),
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
        UserConfigManager.save_config(cfg)

    def connect_auto_save(self):
        for w in (self.lang_from_combo, self.lang_to_combo, self.page_combo, self.output_mode_combo):
            w.currentTextChanged.connect(self.save_current_config)
        for w in (self.skip_fonts_check, self.ignore_cache_check, self.auto_gloss_check,
                  self.auto_open_check, self.chunk_check, self.scan_mode_check,
                  self.ocr_mode_check, self.translate_tables_check, self.translate_figures_check):
            w.toggled.connect(self.save_current_config)
        for w in (self.threads_spin, self.chunk_size_spin, self.chunk_delay_spin):
            w.valueChanged.connect(self.save_current_config)

    # ══════════════════════════════════════════════════════════
    #  提示词 / 术语库 导入导出
    # ══════════════════════════════════════════════════════════
    def _import_prompt(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入提示词", "", "文本文件 (*.txt)")
        if path:
            try:
                with open(path, "r", encoding="utf-8") as f:
                    self.prompt_edit.setPlainText(f.read())
                self.save_current_config()
            except Exception as e:
                QMessageBox.warning(self, "导入失败", str(e))

    def _export_prompt(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出提示词", "prompt.txt", "文本文件 (*.txt)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.prompt_edit.toPlainText())
            except Exception as e:
                QMessageBox.warning(self, "导出失败", str(e))

    def _import_glossary(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入术语库", "", "术语文件 (*.txt *.csv)")
        if not path:
            return
        try:
            lines = []
            with open(path, "r", encoding="utf-8-sig") as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith("#"):
                        continue
                    for sep in ("\t", ","):
                        if sep in line and "=" not in line:
                            a, _, b = line.partition(sep)
                            line = f"{a.strip()}={b.strip()}"
                            break
                    lines.append(line)
            self.glossary_edit.setPlainText("\n".join(lines))
            self.save_current_config()
        except Exception as e:
            QMessageBox.warning(self, "导入失败", str(e))

    def _export_glossary(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出术语库", "glossary.txt", "文本文件 (*.txt)")
        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.glossary_edit.toPlainText())
            except Exception as e:
                QMessageBox.warning(self, "导出失败", str(e))

    def _parse_glossary(self) -> dict:
        out = {}
        for line in self.glossary_edit.toPlainText().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            src, _, dst = line.partition("=")
            if src.strip() and dst.strip():
                out[src.strip()] = dst.strip()
        return out

    # ══════════════════════════════════════════════════════════
    #  页码
    # ══════════════════════════════════════════════════════════
    def get_selected_pages(self):
        choice = PAGE_OPTIONS.get(self.page_combo.currentText())
        if choice == "custom":
            text = self.custom_page_edit.text().strip()
            if not text:
                return None
            try:
                return parse_page_range(text) or None
            except Exception:
                QMessageBox.warning(self, "页码格式不对", "请按「1-5, 8, 10-12」的格式填写")
                return None
        return choice

    # ══════════════════════════════════════════════════════════
    #  翻译
    # ══════════════════════════════════════════════════════════
    def _set_busy(self, busy: bool):
        self.translate_btn.setEnabled(not busy)
        self.preview_first_btn.setEnabled(not busy)
        self.cancel_btn.setEnabled(busy)
        if busy:
            for b in (self.mono_btn, self.dual_btn, self.side_by_side_btn):
                b.setEnabled(False)

    def _set_progress_done(self, done: bool):
        self.progress_bar.setProperty("done", bool(done))
        self.progress_bar.style().unpolish(self.progress_bar)
        self.progress_bar.style().polish(self.progress_bar)

    def preview_first_page(self):
        if not self.batch_files:
            QMessageBox.warning(self, "提示", "请先添加 PDF 文件")
            return
        self.page_combo.setCurrentText("仅首页")
        self.output_mode_combo.setCurrentText("双语交替")
        self.start_translation()

    def start_translation(self):
        files = list(self.batch_files)
        if not files:
            QMessageBox.warning(self, "提示", "请先添加 PDF 文件")
            return
        if not self.current_file:
            self.current_file = files[0]

        service = self.service_combo.currentText()
        cls_name = SERVICES.get(service, ("", ""))[0]
        tr_cls = get_translator_class(cls_name)
        if not tr_cls:
            QMessageBox.warning(self, "提示", f"无法加载翻译器：{cls_name}")
            return

        # ── 翻译前检查 ──
        problems = []
        if self.lang_from_combo.currentText() == self.lang_to_combo.currentText():
            problems.append("源语言和目标语言相同")
        for env_name, edit in self._api_inputs.items():
            if "KEY" in env_name.upper() and not edit.text().strip():
                problems.append("API 密钥未填写")
        try:
            doc = fitz.open(self.current_file)
            if doc.is_encrypted:
                problems.append("PDF 文件已加密，无法翻译")
            doc.close()
        except Exception:
            problems.append("PDF 文件可能已损坏")
        if problems:
            QMessageBox.warning(self, "翻译前检查", "发现以下问题：\n\n" + "\n".join(f"  · {p}" for p in problems))
            return

        self.save_current_config()

        prompt_text = self.prompt_edit.toPlainText().strip()
        params = {
            "translator": tr_cls,
            "lang_from": LANG_MAP[self.lang_from_combo.currentText()],
            "lang_to": LANG_MAP[self.lang_to_combo.currentText()],
            "pages": self.get_selected_pages(),
            "threads": self.threads_spin.value(),
            "envs": self._collect_envs(),
            "prompt": Template(prompt_text) if prompt_text else None,
            "skip_subset_fonts": self.skip_fonts_check.isChecked(),
            "auto_glossary": self.auto_gloss_check.isChecked(),
            "ignore_cache": self.ignore_cache_check.isChecked(),
            "vfont": self.vfont_edit.text().strip(),
            "output_mode": OUTPUT_MODES[self.output_mode_combo.currentText()],
            "chunk_enabled": self.chunk_check.isChecked(),
            "chunk_size": self.chunk_size_spin.value(),
            "chunk_delay": self.chunk_delay_spin.value(),
            "scan_mode": self.scan_mode_check.isChecked(),
            "translate_tables": self.translate_tables_check.isChecked(),
            "translate_figures": self.translate_figures_check.isChecked(),
            "ocr_mode": self.ocr_mode_check.isChecked(),
            "glossary": self._parse_glossary(),
        }

        self._clear_outputs()
        self._set_busy(True)
        self._set_progress_done(False)
        self.progress_bar.setValue(0)

        if len(files) > 1:
            self._batch_outputs = []
            self._batch_errors = {}
            self.status_label.setText(f"正在批量翻译 {len(files)} 个文件…")
            self.batch_worker = BatchTranslateWorker(files, params, self)
            self.batch_worker.started_file.connect(self._on_batch_started)
            self.batch_worker.progress.connect(self._on_progress)
            self.batch_worker.file_finished.connect(self._on_batch_file_finished)
            self.batch_worker.file_error.connect(self._on_batch_file_error)
            self.batch_worker.batch_finished.connect(self._on_batch_finished)
            self.batch_worker.start()
        else:
            params["file_path"] = files[0]
            self.status_label.setText("正在翻译…")
            self.worker = TranslateWorker(params, self)
            self.worker.progress.connect(self._on_progress)
            self.worker.finished.connect(self._on_finished)
            self.worker.error.connect(self._on_error)
            self.worker.start()

    def cancel_translation(self):
        for w in (self.worker, self.batch_worker):
            if w is not None and w.isRunning():
                w.cancel()
        self.status_label.setText("正在取消…")

    def _on_progress(self, percent: int, desc: str):
        self.progress_bar.setValue(max(0, min(100, int(percent))))
        if desc:
            self.status_label.setText(desc)

    def _clear_outputs(self):
        self.output_paths = {}
        for b in (self.mono_btn, self.dual_btn, self.side_by_side_btn):
            b.setEnabled(False)
        self.progress_bar.setValue(0)
        self._set_progress_done(False)

    def _show_outputs(self, result: dict):
        self.output_paths = dict(result or {})
        labels = {"mono": self.mono_btn, "dual": self.dual_btn, "side_by_side": self.side_by_side_btn}
        for key, btn in labels.items():
            p = self.output_paths.get(key)
            btn.setEnabled(bool(p and os.path.exists(p)))

    def _on_finished(self, result: dict):
        self._set_busy(False)
        self._set_progress_done(True)
        self.progress_bar.setValue(100)
        self.status_label.setText("翻译完成")
        self._show_outputs(result)
        if self.auto_open_check.isChecked():
            for key in ("dual", "mono", "side_by_side"):
                p = (result or {}).get(key)
                if p and os.path.exists(p):
                    QDesktopServices.openUrl(QUrl.fromLocalFile(p))
                    break

    def _on_error(self, msg: str):
        self._set_busy(False)
        self.status_label.setText("翻译失败")
        QMessageBox.critical(self, "翻译失败", str(msg))

    # ── 批量 ──
    def _on_batch_started(self, index, total, name):
        self.status_label.setText(f"正在翻译 {index}/{total}：{name}")

    def _on_batch_file_finished(self, name, result):
        self._batch_outputs.append((name, result))
        self._show_outputs(result)

    def _on_batch_file_error(self, name, msg):
        self._batch_errors[name] = msg

    def _on_batch_finished(self, ok: int, fail: int):
        self._set_busy(False)
        self._set_progress_done(True if ok else False)
        self.status_label.setText(f"批量翻译完成：成功 {ok} 个，失败 {fail} 个")
        if self._batch_outputs:
            lines = [f"成功 {ok} 个，失败 {fail} 个"]
            if self._batch_errors:
                lines.append("")
                for name, msg in list(self._batch_errors.items())[:5]:
                    lines.append(f"· {name}：{str(msg).splitlines()[0][:80]}")
            QMessageBox.information(self, "批量翻译结果", "\n".join(lines))

    # ══════════════════════════════════════════════════════════
    #  输出
    # ══════════════════════════════════════════════════════════
    def open_output_file(self, kind: str):
        p = self.output_paths.get(kind)
        if p and os.path.exists(p):
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))
        else:
            QMessageBox.information(self, "提示", "这个格式没有生成，可能所选输出模式不包含它")

    def open_output_folder(self):
        from ui.translate_worker import OUTPUT_DIR
        folder = os.path.abspath(str(OUTPUT_DIR))
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def shutdown(self):
        for w in (self.worker, self.batch_worker):
            try:
                if w is not None and w.isRunning():
                    w.cancel()
                    w.wait(1500)
            except Exception:
                pass