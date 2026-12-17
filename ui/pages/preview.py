# -*- coding: utf-8 -*-
"""右栏 PDF 预览组件：按需渲染可见页、缩放、翻页、缩略图、全屏。"""
import fitz
from collections import OrderedDict

from PyQt5.QtCore import Qt, pyqtSignal, QTimer
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QLabel, QPushButton,
    QLineEdit, QListWidget, QListWidgetItem, QFrame,
)

from ui import theme


class _PageCache:
    """页面渲染结果 LRU 缓存。"""

    def __init__(self, max_size=12):
        self._data = OrderedDict()
        self.max_size = max_size

    def get(self, key):
        if key in self._data:
            self._data.move_to_end(key)
            return self._data[key]
        return None

    def put(self, key, value):
        if len(self._data) >= self.max_size:
            self._data.popitem(last=False)
        self._data[key] = value

    def clear(self):
        self._data.clear()


class PDFPreviewWidget(QWidget):
    """PDF 预览：滚动的页面列表 + 底部工具条。"""

    fullscreen_clicked = pyqtSignal()
    pdf_dropped = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._doc = None
        self._path = ""
        self._zoom = 1.0
        self._dark = False
        self._cache = _PageCache()
        self._page_labels = []
        self._rendered = set()
        self._cur_page = 1
        self._thumbs_ready = False
        self.setAcceptDrops(True)
        self.setup_ui()

    # ── UI ──
    def setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

        # 顶部：标题
        head = QHBoxLayout()
        head.setContentsMargins(2, 0, 2, 0)
        title = QLabel("PDF 预览")
        title.setObjectName("SectionTitle")
        head.addWidget(title)
        head.addStretch()
        root.addLayout(head)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(4)

        # 缩略图列（默认隐藏）
        self.thumb_list = QListWidget()
        self.thumb_list.setFixedWidth(116)
        self.thumb_list.setIconSize(self.thumb_list.iconSize())
        self.thumb_list.setVisible(False)
        self.thumb_list.currentRowChanged.connect(self._on_thumb_clicked)
        body.addWidget(self.thumb_list)

        # 页面滚动区
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().valueChanged.connect(self._schedule_render)

        self.container = QWidget()
        self.pages_layout = QVBoxLayout(self.container)
        self.pages_layout.setContentsMargins(12, 12, 12, 12)
        self.pages_layout.setSpacing(10)
        self.pages_layout.setAlignment(Qt.AlignHCenter | Qt.AlignTop)
        self.scroll.setAcceptDrops(True)
        self.scroll.viewport().setAcceptDrops(True)
        self.scroll.setWidget(self.container)
        body.addWidget(self.scroll, 1)
        root.addLayout(body, 1)

        # 空状态提示（盖在滚动区中央）
        self.hint = QLabel("把单个 PDF 拖到这里")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setObjectName("Hint")
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint.setParent(self.scroll.viewport())
        self.hint.show()

        # 底部工具条
        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.prev_btn = QPushButton("‹")
        self.prev_btn.setFixedWidth(30)
        self.prev_btn.setToolTip("上一页")
        self.prev_btn.clicked.connect(self.prev_page)
        self.page_input = QLineEdit("1")
        self.page_input.setFixedWidth(42)
        self.page_input.setAlignment(Qt.AlignCenter)
        self.page_input.returnPressed.connect(self._on_page_input)
        self.page_total = QLabel("/ 0")
        self.page_total.setObjectName("Hint")
        self.next_btn = QPushButton("›")
        self.next_btn.setFixedWidth(30)
        self.next_btn.setToolTip("下一页")
        self.next_btn.clicked.connect(self.next_page)
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setFixedWidth(30)
        self.zoom_out_btn.setToolTip("缩小")
        self.zoom_out_btn.clicked.connect(self.zoom_out)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setFixedWidth(44)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(30)
        self.zoom_in_btn.setToolTip("放大")
        self.zoom_in_btn.clicked.connect(self.zoom_in)
        self.fit_btn = QPushButton("适应")
        self.fit_btn.setToolTip("按宽度适应")
        self.fit_btn.clicked.connect(self.fit_width)
        self.thumbs_btn = QPushButton("缩略图")
        self.thumbs_btn.setCheckable(True)
        self.thumbs_btn.toggled.connect(self.toggle_thumbnails)
        self.fullscreen_btn = QPushButton("全屏")
        self.fullscreen_btn.clicked.connect(self.fullscreen_clicked.emit)
        for w in (self.prev_btn, self.page_input, self.page_total, self.next_btn):
            bar.addWidget(w)
        bar.addStretch()
        for w in (self.zoom_out_btn, self.zoom_label, self.zoom_in_btn, self.fit_btn,
                  self.thumbs_btn, self.fullscreen_btn):
            bar.addWidget(w)
        root.addLayout(bar)
        self._set_doc_controls(False)

    def _set_doc_controls(self, on: bool):
        for w in (self.prev_btn, self.next_btn, self.zoom_out_btn, self.zoom_in_btn,
                  self.fit_btn, self.thumbs_btn, self.fullscreen_btn):
            w.setEnabled(on)
        self.page_input.setEnabled(on)
        self.page_total.setText(f"/ {len(self._page_labels)}" if on else "/ 0")

    # ── 文档 ──
    def apply_theme(self, dark: bool):
        self._dark = bool(dark)
        self.hint.setStyleSheet(f"color: {theme.colors(dark)['muted']}; font-size: 14px;")
        self.scroll.viewport().setStyleSheet(
            f"background: {theme.colors(dark)['preview_bg']};")

    def load_pdf(self, file_path: str):
        self.clear()
        try:
            self._doc = fitz.open(file_path)
        except Exception:
            self._doc = None
            self.hint.setText("这个 PDF 打不开")
            self.hint.show()
            return False
        self._path = file_path
        self.hint.hide()
        self._cache.clear()
        self._page_labels = []
        self._rendered.clear()
        while self.pages_layout.count():
            it = self.pages_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        n = len(self._doc)
        w_max = max((self._doc[i].rect.width for i in range(min(n, 30))), default=595)
        vp_w = max(200, self.scroll.viewport().width() - 24)
        self._zoom = max(0.2, min(3.0, vp_w / max(1.0, w_max)))
        for i in range(n):
            lab = QLabel()
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet(f"background: {theme.colors(self._dark)['page_frame']};")
            self.pages_layout.addWidget(lab, 0, Qt.AlignHCenter)
            self._page_labels.append(lab)
        self._set_doc_controls(True)
        self._thumbs_ready = False
        self.thumbs_btn.setChecked(False)
        self._cur_page = 1
        self._apply_layout()
        self.scroll.verticalScrollBar().setValue(0)
        self._render_visible()
        self._emit_page()

    def clear(self):
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
        self._path = ""
        self._cache.clear()
        self._rendered.clear()
        for lab in self._page_labels:
            lab.deleteLater()
        self._page_labels = []
        self._set_doc_controls(False)
        self.thumb_list.clear()
        self.thumbs_btn.setChecked(False)
        self.hint.setText("把单个 PDF 拖到这里")
        self.hint.show()

    # ── 布局/渲染 ──
    def _apply_layout(self):
        if self._doc is None:
            return
        for i, lab in enumerate(self._page_labels):
            r = self._doc[i].rect
            w = max(40, int(r.width * self._zoom))
            h = max(40, int(r.height * self._zoom))
            lab.setFixedSize(w, h)
            lab.clear()
        self._rendered.clear()
        self._cache.clear()

    def _schedule_render(self, *_):
        QTimer.singleShot(0, self._render_visible)

    def _render_visible(self):
        if self._doc is None:
            return
        vp = self.scroll.viewport()
        top = self.scroll.verticalScrollBar().value()
        bottom = top + vp.height()
        first = last = None
        y = 12
        for i, lab in enumerate(self._page_labels):
            h = lab.height() + 10
            if y + h >= top - vp.height() // 2 and y <= bottom + vp.height() // 2:
                if first is None:
                    first = i
                last = i
                self._render_page(i)
            y += h
        if first is not None:
            # 当前页 = 视口中心最近的页
            center = top + vp.height() // 2
            y = 12
            best_i, best_d = first, 10 ** 9
            for i, lab in enumerate(self._page_labels):
                h = lab.height() + 10
                d = abs((y + h / 2) - center)
                if d < best_d:
                    best_i, best_d = i, d
                y += h
            if best_i + 1 != self._cur_page:
                self._cur_page = best_i + 1
                self._emit_page()

    def _render_page(self, i: int):
        if self._doc is None or i in self._rendered:
            return
        key = (i, round(self._zoom, 3), self._dark)
        pm = self._cache.get(key)
        if pm is None:
            try:
                dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
                z = self._zoom * dpr
                pix = self._doc[i].get_pixmap(matrix=fitz.Matrix(z, z), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                pm = QPixmap.fromImage(img.copy())
                pm.setDevicePixelRatio(dpr)
                self._cache.put(key, pm)
            except Exception:
                return
        lab = self._page_labels[i]
        lab.setPixmap(pm)
        self._rendered.add(i)

    def _emit_page(self):
        self.page_input.setText(str(self._cur_page) if self._doc is not None else "1")
        if self.thumb_list.isVisible() and self._thumbs_ready:
            self.thumb_list.blockSignals(True)
            self.thumb_list.setCurrentRow(self._cur_page - 1)
            self.thumb_list.blockSignals(False)

    # ── 事件 ──
    @staticmethod
    def _single_pdf_from_mime(mime):
        """拖入内容里只取第一个 PDF 文件路径（不支持多文件）。"""
        if not mime.hasUrls():
            return ""
        for u in mime.urls():
            if u.isLocalFile():
                p = u.toLocalFile()
                if p.lower().endswith(".pdf"):
                    return p
        return ""

    def _handle_drag_event(self, event) -> bool:
        if self._single_pdf_from_mime(event.mimeData()):
            event.acceptProposedAction()
            return True
        return False

    def _handle_drop_event(self, event) -> bool:
        p = self._single_pdf_from_mime(event.mimeData())
        if p:
            event.acceptProposedAction()
            self.pdf_dropped.emit(p)
            return True
        return False

    def dragEnterEvent(self, event):
        if not self._handle_drag_event(event):
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if not self._handle_drag_event(event):
            super().dragMoveEvent(event)

    def dropEvent(self, event):
        if not self._handle_drop_event(event):
            super().dropEvent(event)

    def eventFilter(self, obj, event):
        if obj is self.scroll.viewport():
            et = event.type()
            if et == event.Resize:
                self.hint.setGeometry(self.scroll.viewport().rect())
                if self._doc is not None:
                    self._render_visible()
            elif et == event.DragEnter or et == event.DragMove:
                self._handle_drag_event(event)
                return True
            elif et == event.Drop:
                self._handle_drop_event(event)
                return True
        return super().eventFilter(obj, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._schedule_render()

    # ── 翻页 / 缩放 ──
    def prev_page(self):
        self.go_to_page(self._cur_page - 1)

    def next_page(self):
        self.go_to_page(self._cur_page + 1)

    def go_to_page(self, page_num: int):
        if self._doc is None or not self._page_labels:
            return
        page_num = max(1, min(len(self._page_labels), int(page_num)))
        y = 12
        for i in range(page_num - 1):
            y += self._page_labels[i].height() + 10
        self.scroll.verticalScrollBar().setValue(y)
        self._render_visible()

    def _on_page_input(self):
        try:
            self.go_to_page(int(self.page_input.text().strip()))
        except ValueError:
            self.page_input.setText(str(self._cur_page))

    def _set_zoom(self, z: float):
        if self._doc is None:
            return
        self._zoom = max(0.2, min(4.0, z))
        self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")
        self._apply_layout()
        self.go_to_page(self._cur_page)

    def zoom_in(self):
        self._set_zoom(self._zoom * 1.15)

    def zoom_out(self):
        self._set_zoom(self._zoom / 1.15)

    def fit_width(self):
        if self._doc is None:
            return
        w_max = max((self._doc[i].rect.width for i in range(min(len(self._page_labels), 30))), default=595)
        vp_w = max(200, self.scroll.viewport().width() - 24)
        self._set_zoom(vp_w / max(1.0, w_max))

    # ── 缩略图 ──
    def toggle_thumbnails(self, checked: bool):
        self.thumb_list.setVisible(bool(checked) and self._doc is not None)
        if checked and self._doc is not None and not self._thumbs_ready:
            self._build_thumbs()

    def _build_thumbs(self):
        self.thumb_list.clear()
        n = min(len(self._page_labels), 300)
        for i in range(n):
            try:
                pix = self._doc[i].get_pixmap(matrix=fitz.Matrix(0.16, 0.16), alpha=False)
                img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                item = QListWidgetItem(QPixmap.fromImage(img.copy()), f" 第 {i + 1} 页")
            except Exception:
                item = QListWidgetItem(f" 第 {i + 1} 页")
            self.thumb_list.addItem(item)
        self._thumbs_ready = True
        if self._cur_page - 1 < self.thumb_list.count():
            self.thumb_list.blockSignals(True)
            self.thumb_list.setCurrentRow(self._cur_page - 1)
            self.thumb_list.blockSignals(False)

    def _on_thumb_clicked(self, row: int):
        if row >= 0:
            self.go_to_page(row + 1)