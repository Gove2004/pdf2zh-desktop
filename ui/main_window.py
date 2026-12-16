# -*- coding: utf-8 -*-
"""主窗口：直接铺翻译页（参数面板 + PDF 预览），主题切换按钮在参数面板底部。"""
import os
import sys

from PyQt5.QtCore import QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import QMainWindow

from ui import theme
from ui.config import UserConfigManager
from ui.version import APP_NAME
from ui.pages.translate_page import TranslatePage

# 界面字号（逻辑像素）
BASE_FONT = 10


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        cfg = UserConfigManager.load_config() or {}
        self.is_dark = bool(cfg.get("dark_mode", False))

        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(900, 600)
        self.resize(1200, 780)
        self._set_window_icon()
        self.setAcceptDrops(True)
        self.setup_ui()
        self._apply_theme(self.is_dark, persist=False)

    def _set_window_icon(self):
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for name in ("app_icon.png", "icon.png"):
            p = os.path.join(base, "assets", name)
            if os.path.exists(p):
                self.setWindowIcon(QIcon(p))
                break

    def setup_ui(self):
        self.translate_page = TranslatePage(self)
        self.translate_page.theme_toggle_requested.connect(
            lambda: self._apply_theme(not self.is_dark, persist=True))
        self.setCentralWidget(self.translate_page)

    # ══════════════════════════════════════════════════════════
    #  主题
    # ══════════════════════════════════════════════════════════
    def _apply_theme(self, dark=None, persist=False):
        cfg = UserConfigManager.load_config() or {}
        if dark is None:
            dark = bool(cfg.get("dark_mode", False))
        self.is_dark = bool(dark)
        theme.apply(BASE_FONT, self.is_dark)
        self.translate_page.preview.apply_theme(self.is_dark)
        self.translate_page.theme_btn.setText("白天" if self.is_dark else "夜晚")
        self._apply_native_titlebar()
        if persist:
            cfg["dark_mode"] = self.is_dark
            UserConfigManager.save_config(cfg)

    def showEvent(self, event):
        super().showEvent(event)
        if not getattr(self, "_titlebar_applied", False):
            # 窗口显示后再碰 winId：在 show() 之前调 winId() 会同步创建原生窗口，实测首屏多等好几秒
            QTimer.singleShot(0, self._apply_native_titlebar)

    def _apply_native_titlebar(self):
        """Windows 深色标题栏（DWM），非 Windows 或旧系统静默跳过。"""
        if sys.platform != "win32" or not self.isVisible():
            return
        try:
            import ctypes
            hwnd = int(self.winId())
            self._titlebar_applied = True
            hwnd = ctypes.windll.user32.GetParent(hwnd) or hwnd
            value = ctypes.c_int(1 if self.is_dark else 0)
            for attr in (20, 19):
                if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        hwnd, attr, ctypes.byref(value), ctypes.sizeof(value)) == 0:
                    break
            ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0004)
        except Exception:
            pass

    # ══════════════════════════════════════════════════════════
    #  文件拖放 / 关闭
    # ══════════════════════════════════════════════════════════
    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if mime.hasUrls() and any(u.toLocalFile().lower().endswith(".pdf") for u in mime.urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        pdfs = [p for p in paths if p.lower().endswith(".pdf") and os.path.isfile(p)]
        if pdfs:
            self.translate_page.add_files(pdfs)
            event.acceptProposedAction()

    def closeEvent(self, event):
        try:
            self.translate_page.shutdown()
        except Exception:
            pass
        super().closeEvent(event)