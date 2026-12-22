# -*- coding: utf-8 -*-
"""右栏 PDF 预览组件：后台渲染可见页、缩放、翻页、缩略图、全屏。

渲染在独立 QThread 中打开自己的 fitz 文档进行（不跨线程共享 Document），
QImage 通过信号传回 GUI 线程再转 QPixmap；页面缓存按字节预算淘汰。
"""
from __future__ import annotations

import logging
import os
import queue
import threading
from collections import OrderedDict

import fitz
from PyQt5.QtCore import Qt, pyqtSignal, QTimer, QThread
from PyQt5.QtGui import QIcon, QImage, QPixmap
from PyQt5.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QLabel, QPushButton,
    QLineEdit, QListWidget, QListWidgetItem, QFrame,
)

from ui import theme

logger = logging.getLogger(__name__)


def _cache_budget_bytes() -> int:
    try:
        mb = int(os.environ.get("PDF2ZH_PREVIEW_CACHE_MB", "180"))
    except ValueError:
        mb = 180
    return max(32, mb) * 1024 * 1024


class _PageCache:
    """页面渲染结果缓存：按实际像素字节数做 LRU 淘汰，避免高缩放吃光内存。"""

    def __init__(self, max_bytes: int | None = None):
        self._data: OrderedDict = OrderedDict()
        self._total = 0
        self.max_bytes = max_bytes or _cache_budget_bytes()

    @staticmethod
    def _size(pixmap: QPixmap) -> int:
        try:
            return max(1, pixmap.width() * pixmap.height() * 4)
        except Exception:
            return 1

    def get(self, key):
        item = self._data.get(key)
        if item is None:
            return None
        self._data.move_to_end(key)
        return item[0]

    def put(self, key, value):
        old = self._data.pop(key, None)
        if old is not None:
            self._total -= old[1]
        size = self._size(value)
        if size > self.max_bytes:
            return
        while self._data and self._total + size > self.max_bytes:
            _, (_, old_size) = self._data.popitem(last=False)
            self._total -= old_size
        self._data[key] = (value, size)
        self._total += size

    def drop_where(self, predicate):
        for key in [k for k in self._data if predicate(k)]:
            _, (_, size) = self._data.pop(key)
            self._total -= size

    def clear(self):
        self._data.clear()
        self._total = 0


class _RenderWorker(QThread):
    """独立线程渲染器：页面与缩略图都在这里用线程私有的 fitz 文档生成。"""

    page_ready = pyqtSignal(int, int, float, bool, QImage, float)
    thumb_ready = pyqtSignal(int, int, QImage)
    thumbs_done = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._q: queue.Queue = queue.Queue()
        self._stop = threading.Event()
        self._doc = None
        self._doc_path = ""
        self._gen = 0
        self._desired_lock = threading.Lock()
        self._desired: set[int] = set()
        self._desired_gen = -1

    def set_document(self, path: str, gen: int):
        self._q.put(("open", path, gen))

    def set_desired(self, indexes, gen: int):
        with self._desired_lock:
            self._desired = set(indexes)
            self._desired_gen = gen

    def request_page(self, path: str, i: int, zoom: float, dark: bool,
                     dpr: float, gen: int):
        self._q.put(("page", path, i, zoom, dark, dpr, gen))

    def request_thumbs(self, path: str, n: int, gen: int):
        self._q.put(("thumbs", path, n, gen))

    def stop(self):
        self._stop.set()
        self._q.put(None)

    def _wanted(self, i: int, gen: int) -> bool:
        with self._desired_lock:
            if self._desired_gen != gen:
                return True
            return not self._desired or i in self._desired

    def _close_doc(self):
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
            self._doc_path = ""

    def _open_doc(self, path: str, gen: int):
        self._close_doc()
        self._gen = gen
        if not path:
            return
        try:
            self._doc = fitz.open(path)
            self._doc_path = path
        except Exception as e:
            logger.warning("预览线程打开 PDF 失败：%s", e)
            self._doc = None

    def run(self):
        try:
            while not self._stop.is_set():
                try:
                    task = self._q.get(timeout=0.2)
                except queue.Empty:
                    continue
                if task is None:
                    break
                kind = task[0]
                try:
                    if kind == "open":
                        _, path, gen = task
                        self._open_doc(path, gen)
                    elif kind == "page":
                        _, path, i, zoom, dark, dpr, gen = task
                        if gen != self._gen or self._doc is None:
                            continue
                        if path != self._doc_path:
                            self._open_doc(path, gen)
                            if self._doc is None:
                                continue
                        if not self._wanted(i, gen):
                            continue
                        if i < 0 or i >= self._doc.page_count:
                            continue
                        z = max(0.01, float(zoom) * float(dpr))
                        pix = self._doc[i].get_pixmap(
                            matrix=fitz.Matrix(z, z), alpha=False
                        )
                        img = QImage(
                            pix.samples, pix.width, pix.height, pix.stride,
                            QImage.Format_RGB888,
                        ).copy()
                        self.page_ready.emit(gen, i, float(zoom), bool(dark), img, float(dpr))
                    elif kind == "thumbs":
                        _, path, n, gen = task
                        if gen != self._gen or self._doc is None:
                            if path:
                                self._open_doc(path, gen)
                            if self._doc is None:
                                continue
                        if path != self._doc_path:
                            self._open_doc(path, gen)
                        for i in range(min(int(n), self._doc.page_count if self._doc else 0)):
                            if self._stop.is_set() or gen != self._gen:
                                break
                            try:
                                pix = self._doc[i].get_pixmap(
                                    matrix=fitz.Matrix(0.18, 0.18), alpha=False
                                )
                                img = QImage(
                                    pix.samples, pix.width, pix.height, pix.stride,
                                    QImage.Format_RGB888,
                                ).copy()
                                self.thumb_ready.emit(gen, i, img)
                            except Exception:
                                continue
                        self.thumbs_done.emit(gen)
                except Exception as e:
                    logger.debug("预览渲染任务失败：%s", e)
        finally:
            self._close_doc()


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
        self._rendered: set[int] = set()
        self._requested: set[int] = set()
        self._cur_page = 1
        self._thumbs_ready = False
        self._render_gen = 0
        self._thumbs_requested_gen = -1
        self.setAcceptDrops(True)
        self.setup_ui()

        self._render_timer = QTimer(self)
        self._render_timer.setSingleShot(True)
        self._render_timer.setInterval(25)
        self._render_timer.timeout.connect(self._render_visible)

        self._render_worker = _RenderWorker(self)
        self._render_worker.page_ready.connect(self._on_page_ready)
        self._render_worker.thumb_ready.connect(self._on_thumb_ready)
        self._render_worker.thumbs_done.connect(self._on_thumbs_done)
        self._render_worker.start()

    # ── UI ──
    def setup_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(4)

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

        # 缩略图列（默认隐藏，后台分批生成）
        self.thumb_list = QListWidget()
        self.thumb_list.setFixedWidth(116)
        self.thumb_list.setIconSize(self.thumb_list.iconSize())
        self.thumb_list.setVisible(False)
        self.thumb_list.currentRowChanged.connect(self._on_thumb_clicked)
        body.addWidget(self.thumb_list)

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

        self.hint = QLabel("把单个 PDF 拖到这里")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setObjectName("Hint")
        self.hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hint.setParent(self.scroll.viewport())
        self.hint.show()

        bar = QHBoxLayout()
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(4)
        self.prev_btn = QPushButton("‹")
        self.prev_btn.setFixedWidth(30)
        self.prev_btn.setToolTip("上一页")
        self.prev_btn.setAccessibleName("上一页")
        self.prev_btn.clicked.connect(self.prev_page)
        self.page_input = QLineEdit("1")
        self.page_input.setFixedWidth(42)
        self.page_input.setAlignment(Qt.AlignCenter)
        self.page_input.setAccessibleName("当前页码")
        self.page_input.returnPressed.connect(self._on_page_input)
        self.page_total = QLabel("/ 0")
        self.page_total.setObjectName("Hint")
        self.next_btn = QPushButton("›")
        self.next_btn.setFixedWidth(30)
        self.next_btn.setToolTip("下一页")
        self.next_btn.setAccessibleName("下一页")
        self.next_btn.clicked.connect(self.next_page)
        self.zoom_out_btn = QPushButton("−")
        self.zoom_out_btn.setFixedWidth(30)
        self.zoom_out_btn.setToolTip("缩小")
        self.zoom_out_btn.setAccessibleName("缩小预览")
        self.zoom_out_btn.clicked.connect(self.zoom_out)
        self.zoom_label = QLabel("100%")
        self.zoom_label.setFixedWidth(44)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.zoom_in_btn = QPushButton("+")
        self.zoom_in_btn.setFixedWidth(30)
        self.zoom_in_btn.setToolTip("放大")
        self.zoom_in_btn.setAccessibleName("放大预览")
        self.zoom_in_btn.clicked.connect(self.zoom_in)
        self.fit_btn = QPushButton("适应")
        self.fit_btn.setToolTip("按宽度适应")
        self.fit_btn.setAccessibleName("适应宽度")
        self.fit_btn.clicked.connect(self.fit_width)
        self.thumbs_btn = QPushButton("缩略图")
        self.thumbs_btn.setCheckable(True)
        self.thumbs_btn.setAccessibleName("显示或隐藏缩略图")
        self.thumbs_btn.toggled.connect(self.toggle_thumbnails)
        self.fullscreen_btn = QPushButton("全屏")
        self.fullscreen_btn.setAccessibleName("预览全屏")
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
        dark = bool(dark)
        changed = dark != self._dark
        self._dark = dark
        self.hint.setStyleSheet(f"color: {theme.colors(dark)['muted']}; font-size: 14px;")
        self.scroll.viewport().setStyleSheet(
            f"background: {theme.colors(dark)['preview_bg']};")
        if changed and self._doc is not None:
            self._cache.drop_where(lambda k: k[2] != dark)
            self._rendered.clear()
            self._requested.clear()
            for lab in self._page_labels:
                lab.clear()
            self._schedule_render()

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
        self._render_gen += 1
        gen = self._render_gen
        self.hint.hide()
        self._cache.clear()
        self._page_labels = []
        self._rendered.clear()
        self._requested.clear()
        while self.pages_layout.count():
            it = self.pages_layout.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        n = len(self._doc)
        w_max = max((self._doc[i].rect.width for i in range(min(n, 30))), default=595)
        vp_w = max(200, self.scroll.viewport().width() - 24)
        self._zoom = max(0.2, min(3.0, vp_w / max(1.0, w_max)))
        self.zoom_label.setText(f"{int(round(self._zoom * 100))}%")
        for i in range(n):
            lab = QLabel()
            lab.setAlignment(Qt.AlignCenter)
            lab.setStyleSheet(f"background: {theme.colors(self._dark)['page_frame']};")
            self.pages_layout.addWidget(lab, 0, Qt.AlignHCenter)
            self._page_labels.append(lab)
        self._set_doc_controls(True)
        self._thumbs_ready = False
        self._thumbs_requested_gen = -1
        self.thumbs_btn.setChecked(False)
        self._cur_page = 1
        self._render_worker.set_document(file_path, gen)
        self._apply_layout(keep_cache=False)
        self.scroll.verticalScrollBar().setValue(0)
        self._render_visible()
        self._emit_page()
        return True

    def clear(self):
        self._render_gen += 1
        gen = self._render_gen
        self._render_worker.set_document("", gen)
        self._render_worker.set_desired(set(), gen)
        if self._doc is not None:
            try:
                self._doc.close()
            except Exception:
                pass
            self._doc = None
        self._path = ""
        self._cache.clear()
        self._rendered.clear()
        self._requested.clear()
        for lab in self._page_labels:
            lab.deleteLater()
        self._page_labels = []
        self._set_doc_controls(False)
        self.thumb_list.clear()
        self._thumbs_ready = False
        self._thumbs_requested_gen = -1
        self.thumbs_btn.setChecked(False)
        self.hint.setText("把单个 PDF 拖到这里")
        self.hint.show()

    # ── 布局/渲染 ──
    def _apply_layout(self, keep_cache: bool = True):
        if self._doc is None:
            return
        for i, lab in enumerate(self._page_labels):
            r = self._doc[i].rect
            w = max(40, int(r.width * self._zoom))
            h = max(40, int(r.height * self._zoom))
            lab.setFixedSize(w, h)
            lab.clear()
        self._rendered.clear()
        self._requested.clear()
        if not keep_cache:
            self._cache.clear()
        else:
            self._cache.drop_where(
                lambda k: k[1] != round(self._zoom, 3) or k[2] != self._dark
            )

    def _schedule_render(self, *_):
        if self._doc is not None:
            self._render_timer.start()

    def _visible_range(self):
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
            y += h
        return first, last, top, vp.height()

    def _render_visible(self):
        if self._doc is None:
            return
        first, last, top, vp_h = self._visible_range()
        if first is None:
            return
        visible = set(range(first, last + 1))
        self._render_worker.set_desired(visible, self._render_gen)
        for i in range(first, last + 1):
            self._render_page(i)
        center = top + vp_h // 2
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
        if pm is not None:
            if 0 <= i < len(self._page_labels):
                self._page_labels[i].setPixmap(pm)
            self._rendered.add(i)
            self._requested.discard(i)
            return
        if i in self._requested:
            return
        self._requested.add(i)
        try:
            dpr = max(1.0, float(self.devicePixelRatioF() or 1.0))
        except Exception:
            dpr = 1.0
        self._render_worker.request_page(
            self._path, i, round(self._zoom, 3), self._dark, dpr, self._render_gen
        )

    def _on_page_ready(self, gen: int, i: int, zoom: float, dark: bool,
                       img: QImage, dpr: float):
        if gen != self._render_gen:
            return
        self._requested.discard(i)
        if round(zoom, 3) != round(self._zoom, 3) or dark != self._dark:
            return
        try:
            pm = QPixmap.fromImage(img)
            pm.setDevicePixelRatio(dpr)
        except Exception:
            return
        key = (i, round(zoom, 3), dark)
        self._cache.put(key, pm)
        if 0 <= i < len(self._page_labels):
            self._page_labels[i].setPixmap(pm)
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
                    self._schedule_render()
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
        self._schedule_render()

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

    # ── 缩略图（后台生成，不阻塞 GUI）──
    def toggle_thumbnails(self, checked: bool):
        self.thumb_list.setVisible(bool(checked) and self._doc is not None)
        if checked and self._doc is not None and not self._thumbs_ready:
            if self._thumbs_requested_gen != self._render_gen:
                self._build_thumbs()

    def _build_thumbs(self):
        self.thumb_list.clear()
        n = min(len(self._page_labels), 300)
        for i in range(n):
            self.thumb_list.addItem(QListWidgetItem(f" 第 {i + 1} 页"))
        self._thumbs_ready = False
        self._thumbs_requested_gen = self._render_gen
        self._render_worker.request_thumbs(self._path, n, self._render_gen)

    def _on_thumb_ready(self, gen: int, i: int, img: QImage):
        if gen != self._render_gen:
            return
        try:
            item = self.thumb_list.item(i)
            if item is not None:
                item.setIcon(QIcon(QPixmap.fromImage(img)))
        except Exception:
            pass

    def _on_thumbs_done(self, gen: int):
        if gen != self._render_gen:
            return
        self._thumbs_ready = True
        if self._cur_page - 1 < self.thumb_list.count():
            self.thumb_list.blockSignals(True)
            self.thumb_list.setCurrentRow(self._cur_page - 1)
            self.thumb_list.blockSignals(False)

    def _on_thumb_clicked(self, row: int):
        if row >= 0:
            self.go_to_page(row + 1)

    def shutdown(self):
        try:
            self._render_timer.stop()
            self._render_worker.stop()
            if not self._render_worker.wait(5000):
                logger.warning("预览渲染线程未在 5 秒内退出，尝试强制结束")
                self._render_worker.terminate()
                self._render_worker.wait(1000)
        except Exception:
            pass
        try:
            if self._doc is not None:
                self._doc.close()
                self._doc = None
        except Exception:
            pass