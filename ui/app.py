# -*- coding: utf-8 -*-
"""应用入口：构建 QApplication、处理 DPI 补偿与单实例，然后打开主窗口。"""
import builtins
import json
import os
import sys


def _setup_dpr_compensation(app):
    """记录屏幕 DPR。Qt 自己会按 DPR 放大逻辑像素，界面字号/间距统一用逻辑像素，不再二次缩放。"""
    screen = app.primaryScreen()
    builtins._pdf2zh_dpr = screen.devicePixelRatio() if screen is not None else 1.0
    builtins._pdf2zh_dpr_scale = 1.0


def ensure_window_visible(window, app):
    """把窗口放到主屏可用区域中央，大小不超过屏幕的 90%（兼容 DPI 缩放）。"""
    screen = app.primaryScreen().availableGeometry()
    sw, sh = screen.width(), screen.height()
    w = max(min(int(sw * 0.9), 1400), min(860, sw - 40))
    h = max(min(int(sh * 0.9), 900), min(560, sh - 40))
    window.resize(w, h)
    window.move(screen.x() + (sw - w) // 2, screen.y() + (sh - h) // 2)


def _pdf_args(argv):
    return [os.path.abspath(a) for a in argv[1:]
            if a.lower().endswith(".pdf") and os.path.isfile(a)]


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)

    from PyQt5.QtCore import Qt, QTimer
    from PyQt5.QtWidgets import QApplication
    from PyQt5.QtNetwork import QLocalServer, QLocalSocket

    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    app = QApplication(argv)
    app.setStyle("Fusion")
    _setup_dpr_compensation(app)

    from ui.main_window import MainWindow

    # ── 单实例：已有实例在跑时，把命令行里的 PDF 路径转发过去，本进程退出 ──
    _key = "pdf2zh-desktop-singleton-lock"
    sock = QLocalSocket()
    sock.connectToServer(_key)
    if sock.waitForConnected(300):
        payload = json.dumps({"files": _pdf_args(argv)}).encode("utf-8")
        try:
            sock.write(payload)
            sock.waitForBytesWritten(800)
        except Exception:
            pass
        sock.disconnectFromServer()
        sock.close()
        return 0
    sock.close()

    server = QLocalServer()
    server.removeServer(_key)
    server.listen(_key)

    window = MainWindow()
    ensure_window_visible(window, app)

    def on_new_connection():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        conn.waitForReadyRead(600)
        raw = conn.readAll().data().decode("utf-8", errors="ignore")
        conn.close()
        try:
            files = json.loads(raw).get("files") or []
        except Exception:
            files = []
        if files:
            window.translate_page.load_single_file(files[0])

    server.newConnection.connect(on_new_connection)

    initial = _pdf_args(argv)
    if initial:
        QTimer.singleShot(300, lambda: window.translate_page.load_single_file(initial[0]))
    window.show()
    window.raise_()
    window.activateWindow()
    return app.exec_()