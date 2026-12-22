"""
pdf2zh 桌面版启动器。
由 pdf2zh.vbs / pdf2zh.bat 调用，使用 pythonw.exe 运行（无控制台窗口）。
错误写入 logs/ 下的日志文件，并通过 Qt 对话框提示用户。

首屏启动只做三件事：设置 DLL 搜索路径、设置 Qt 插件路径、打开窗口。
onnxruntime 与 AI 版面模型的加载都在翻译 worker 线程里按需进行，不阻塞首屏。
"""
import sys
import os
import logging
import traceback
from logging.handlers import RotatingFileHandler
from pathlib import Path
from datetime import datetime

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))   # python312._pth 只含 runtime 与 site-packages，这里补上安装目录（ui 包所在位置）

import app_paths  # noqa: E402

LOG_DIR = app_paths.logs_dir()
# 只保留最近 10 份启动日志，避免无限堆积
try:
    _old_logs = sorted(LOG_DIR.glob("startup_*.log"), key=lambda p: p.stat().st_mtime, reverse=True)
    for _p in _old_logs[10:]:
        try:
            _p.unlink()
        except OSError:
            pass
except Exception:
    pass
LOG_FILE = LOG_DIR / f"startup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"
APP_LOG = LOG_DIR / "app.log"

# pythonw.exe 没有控制台，sys.stdout/stderr 为 None，tqdm 等库写入时会崩溃。
# 同时把 Python 层 stdout/stderr 写到 app.log，避免翻译过程日志丢失。
_stdout_stream = None
try:
    _stdout_stream = open(APP_LOG, "a", encoding="utf-8", buffering=1)
except Exception:
    _stdout_stream = open(os.devnull, "w", encoding="utf-8")
if sys.stdout is None:
    sys.stdout = _stdout_stream
if sys.stderr is None:
    sys.stderr = _stdout_stream

try:
    _root_logger = logging.getLogger()
    if not _root_logger.handlers:
        _handler = RotatingFileHandler(
            str(APP_LOG), maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8"
        )
        _handler.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
        ))
        _root_logger.addHandler(_handler)
        _root_logger.setLevel(logging.INFO)
except Exception:
    pass


def log(msg: str):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}\n")


def show_error_dialog(title: str, message: str):
    """尝试用 Qt 显示错误，失败则用 Windows 原生对话框。"""
    try:
        from PyQt5.QtWidgets import QApplication, QMessageBox
        QApplication.instance() or QApplication(sys.argv)
        msg_box = QMessageBox()
        msg_box.setWindowTitle(title)
        msg_box.setText(message)
        msg_box.setIcon(QMessageBox.Critical)
        msg_box.setDetailedText(f"日志文件: {LOG_FILE}")
        msg_box.exec_()
    except Exception:
        try:
            if sys.platform == "win32":
                import ctypes
                ctypes.windll.user32.MessageBoxW(0, f"{message}\n\n日志文件: {LOG_FILE}", title, 0x10)
            elif sys.platform == "darwin":
                import subprocess
                safe_msg = message.replace('"', "'")[:500]
                subprocess.run(
                    ["osascript", "-e", f'display alert "{title}" message "{safe_msg}" as critical'],
                    check=False, timeout=10,
                )
        except Exception:
            pass


def setup_native_dll_dirs():
    """在 PyQt5 之前把程序自带的本机 DLL 目录加进搜索路径。

    - core/runtime、onnxruntime/capi：onnxruntime 的 pyd 依赖这些目录；
    - 预载 pikepdf 自带的 14.42 版 VC++ 运行库（msvcp140）：onnxruntime 1.21 需要较新的
      运行库，用户电脑上可能只有旧版，统一用安装包里这一份。

    这里只设置路径、装载 DLL，不导入 onnxruntime / onnx（导入和模型加载都在 worker 线程里做）。
    """
    if sys.platform != "win32":
        return
    import ctypes

    app_dir = str(APP_DIR)
    if hasattr(os, "add_dll_directory"):
        for d in (os.path.join(app_dir, "core", "runtime"),
                  os.path.join(app_dir, "core", "site-packages", "onnxruntime", "capi")):
            if os.path.isdir(d):
                os.add_dll_directory(os.path.abspath(d))

    crt_dir = os.path.join(app_dir, "core", "site-packages", "pikepdf")
    try:
        for dll in (
            "concrt140.dll", "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll",
            "msvcp140_atomic_wait.dll", "msvcp140_codecvt_ids.dll",
            "vcruntime140.dll", "vcruntime140_1.dll",
        ):
            p = os.path.join(crt_dir, dll)
            if os.path.isfile(p):
                ctypes.WinDLL(os.path.abspath(p))
        log(f"已载入安装包自带的 VC++ 运行库: {crt_dir}")
    except Exception as e:
        log(f"载入自带 VC++ 运行库失败（改用系统运行库）: {e}")


def main():
    log("=== pdf2zh 桌面版启动 ===")
    log(f"Python: {sys.version}")
    log(f"程序目录: {APP_DIR}")
    log(f"工作目录: {os.getcwd()}")
    log(f"日志目录: {LOG_DIR}")
    log(f"输出目录: {app_paths.output_dir()}")
    try:
        from ui.version import APP_VERSION
        log(f"版本: {APP_VERSION}")
    except Exception:
        pass

    # Windows 发行包：Qt 插件在自带 site-packages 里；macOS 的 .app 由 PyInstaller 自己管理插件路径，不要覆盖
    qt_plugin_path = APP_DIR / "core" / "site-packages" / "PyQt5" / "Qt5" / "plugins"
    if qt_plugin_path.is_dir():
        os.environ["QT_PLUGIN_PATH"] = str(qt_plugin_path)
    os.environ.setdefault("QT_AUTO_SCREEN_SCALE_FACTOR", "1")

    setup_native_dll_dirs()

    try:
        log("导入 ui.app ...")
        from ui.app import main as run_app
        log("导入成功，启动 GUI ...")
        code = run_app(sys.argv)
        log(f"GUI 退出，返回码 {code}")
        sys.exit(code)
    except ImportError as e:
        msg = f"模块导入失败: {e}\n\n请检查安装目录是否完整（core\\site-packages 与 ui 文件夹）。"
        log(f"[ERROR] {msg}\n{traceback.format_exc()}")
        show_error_dialog("pdf2zh - 启动失败", msg)
        sys.exit(1)
    except Exception as e:
        msg = f"程序启动失败: {e}"
        log(f"[ERROR] {msg}\n{traceback.format_exc()}")
        show_error_dialog("pdf2zh - 运行错误", msg)
        sys.exit(1)


if __name__ == "__main__":
    main()