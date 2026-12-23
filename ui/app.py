# -*- coding: utf-8 -*-
"""应用入口：前台启动本地 HTTP 服务（127.0.0.1:11224），并用系统默认浏览器打开界面。

启动脚本（start.bat / start.sh）会在项目目录创建 .venv 并安装依赖后运行本模块：
    python -m ui.app
按 Ctrl+C 或界面左栏底部「退出」可关闭服务。
单实例：端口 11224 已被本程序占用时，把命令行里的单个 PDF 转发过去并打开浏览器标签。
"""
from __future__ import annotations

import logging
import os
import sys
import threading
import traceback
import webbrowser
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app_paths  # noqa: E402
from ui.server import (  # noqa: E402
    DEFAULT_PORT, _probe_instance, ingest_paths, make_server, notify_existing,
)
from ui.version import APP_NAME, APP_VERSION  # noqa: E402


def _setup_logging() -> logging.Logger:
    logger = logging.getLogger("pdf2zh")
    logger.setLevel(logging.INFO)
    if logger.handlers:
        return logger
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(fmt)
    logger.addHandler(stream)
    try:
        log_path = app_paths.logs_dir() / "app.log"
        fileh = RotatingFileHandler(str(log_path), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
        fileh.setFormatter(fmt)
        logger.addHandler(fileh)
    except Exception:
        pass
    return logger


def _install_exception_hook(logger: logging.Logger):
    def _hook(exc_type, exc, tb):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc, tb)
            return
        logger.error("未捕获异常:\n%s", "".join(traceback.format_exception(exc_type, exc, tb)))
    sys.excepthook = _hook


def _pdf_args(argv: list[str]) -> list[str]:
    return [os.path.abspath(a) for a in argv[1:]
            if a and not a.startswith("-") and a.lower().endswith(".pdf") and os.path.isfile(a)]


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)
    logger = _setup_logging()
    _install_exception_hook(logger)
    files = _pdf_args(argv)
    if len(files) > 1:
        logger.info("只支持单个 PDF，已使用第一个文件：%s", os.path.basename(files[0]))
        files = files[:1]

    port = DEFAULT_PORT
    try:
        srv = make_server(port)
    except OSError:
        if _probe_instance(port):
            notify_existing(port, files, open_browser=True)
            return 0
        print(f"端口 {port} 已被其他程序占用，无法启动。请关闭占用该端口的程序后重试。", file=sys.stderr)
        return 1

    if files:
        try:
            ingest_paths(files)
        except Exception as e:
            logger.warning("加载命令行 PDF 失败：%s", e)

    url = f"http://127.0.0.1:{port}/"
    print(f"{APP_NAME} {APP_VERSION} 已启动：{url}")
    print("前台运行中，按 Ctrl+C 退出。")
    logger.info("%s %s 启动，监听 %s，输出目录 %s", APP_NAME, APP_VERSION, url, app_paths.output_dir())
    threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())