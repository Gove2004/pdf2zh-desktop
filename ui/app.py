# -*- coding: utf-8 -*-
"""应用入口：启动本地 HTTP 服务（127.0.0.1）并用系统默认浏览器打开界面。

单实例：从 8765 起依次尝试绑定端口；若端口已被占用且是本程序的实例在监听，
就把命令行里的 PDF 路径转发过去并打开浏览器标签，本进程退出。
需要退出时点界面左栏底部「退出」，或在任务管理器结束 pythonw 进程。
"""
import os
import sys
import threading
import webbrowser

from ui.server import (
    _probe_instance, ingest_paths, make_server, notify_existing,
)

PORT_START = 8765
PORT_END = 8795


def _pdf_args(argv):
    return [os.path.abspath(a) for a in argv[1:]
            if a.lower().endswith(".pdf") and os.path.isfile(a)]


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    files = _pdf_args(argv)

    srv = None
    port = 0
    for p in range(PORT_START, PORT_END):
        try:
            srv = make_server(p)
            port = p
            break
        except OSError:
            # 端口被占用：要是本程序的旧实例，就把文件转过去
            if _probe_instance(p):
                notify_existing(p, files, open_browser=True)
                return 0
            continue
    if srv is None:
        raise RuntimeError("找不到可用的本地端口")

    if files:
        try:
            ingest_paths(files)
        except Exception:
            pass

    url = f"http://127.0.0.1:{port}/"
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())