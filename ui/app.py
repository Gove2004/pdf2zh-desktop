# -*- coding: utf-8 -*-
"""应用入口：构建 QApplication、处理 DPI 补偿与单实例，然后打开主窗口。"""
import builtins
import getpass
import hashlib
import json
import logging
import os
import sys
import traceback

logger = logging.getLogger(__name__)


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


def _instance_key() -> str:
    """按当前用户名区分单实例命名管道，避免多用户/多会话互相干扰。"""
    try:
        user = os.environ.get("USERNAME") or os.environ.get("USER") or getpass.getuser()
    except Exception:
        user = "default"
    digest = hashlib.sha1(user.encode("utf-8", errors="ignore")).hexdigest()[:10]
    return f"pdf2zh-desktop-3.0-{digest}"


def _classify_args(argv):
    """返回 (合法单个 PDF 列表, 无效参数列表)。以 - 开头的启动参数忽略。"""
    files = []
    invalid = []
    for a in argv[1:]:
        if not a or a.startswith("-"):
            continue
        if a.lower().endswith(".pdf") and os.path.isfile(a):
            files.append(os.path.abspath(a))
        else:
            invalid.append(a)
    return files, invalid


def _pdf_args(argv):
    return _classify_args(argv)[0]


def _install_exception_hooks():
    """把未捕获异常与 Qt 警告写入日志，避免 pythonw 下静默丢失。"""
    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logger.error("未捕获异常:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))

    sys.excepthook = _hook
    try:
        from PyQt5.QtCore import qInstallMessageHandler

        def _qt_handler(mode, context, message):
            level = logging.WARNING if mode in (1, 2, 3) else logging.DEBUG
            logger.log(level, "Qt: %s", message)

        qInstallMessageHandler(_qt_handler)
    except Exception:
        pass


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
    _install_exception_hooks()

    from ui.main_window import MainWindow

    key = _instance_key()
    files, invalid = _classify_args(argv)

    # ── 单实例：已有实例在跑时，把命令行参数转发过去，本进程退出 ──
    sock = QLocalSocket()
    sock.connectToServer(key)
    if sock.waitForConnected(300):
        payload = json.dumps({"files": files, "invalid": invalid}).encode("utf-8")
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
    server.removeServer(key)
    server.listen(key)

    window = MainWindow()
    ensure_window_visible(window, app)

    def _notify_open(files, invalid):
        page = window.translate_page
        if files:
            page.load_single_file(files[0])
            if len(files) > 1:
                page.status_label.setText("一次只支持一个 PDF，已打开第一个文件")
        elif invalid:
            page.status_label.setText("仅支持拖入单个 PDF 文件")

    def on_new_connection():
        conn = server.nextPendingConnection()
        if conn is None:
            return
        # 本地 socket 数据可能分多次到达，最多等 1.5 秒
        for _ in range(15):
            if conn.waitForReadyRead(100):
                break
        raw = conn.readAll().data().decode("utf-8", errors="ignore")
        conn.close()
        try:
            data = json.loads(raw)
            if not isinstance(data, dict):
                data = {}
            new_files = data.get("files") or []
            new_invalid = data.get("invalid") or []
        except Exception:
            new_files, new_invalid = [], []
        _notify_open(new_files, new_invalid)

    server.newConnection.connect(on_new_connection)

    if files or invalid:
        QTimer.singleShot(300, lambda: _notify_open(files, invalid))
    window.show()
    window.raise_()
    window.activateWindow()
    return app.exec_()