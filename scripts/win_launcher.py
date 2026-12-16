# -*- coding: utf-8 -*-
"""pdf2zh.exe 的入口脚本，由 PyInstaller 以 --onefile --windowed 打包。

只做一件事：用安装目录里的 core\\runtime\\pythonw.exe 启动 _launcher.py，
并把命令行参数（比如拖到 exe 上的 PDF 路径）原样传过去。
"""
import os
import subprocess
import sys


def _app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _error_box(message):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, message, "pdf2zh - 启动失败", 0x10)
    except Exception:
        pass


def main():
    app_dir = _app_dir()
    pythonw = os.path.join(app_dir, "core", "runtime", "pythonw.exe")
    launcher = os.path.join(app_dir, "_launcher.py")
    if not os.path.isfile(pythonw) or not os.path.isfile(launcher):
        _error_box(
            "找不到运行环境：\n" + pythonw + "\n\n"
            "请把 pdf2zh.exe 放在安装目录里（与 _launcher.py、core 文件夹同级）后再双击。"
        )
        return 1
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen([pythonw, launcher] + sys.argv[1:], cwd=app_dir, creationflags=flags)
    except Exception as e:
        _error_box("启动失败：" + str(e))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())