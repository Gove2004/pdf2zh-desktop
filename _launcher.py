"""
pdf2zh 桌面版启动器。
由 pdf2zh.vbs / pdf2zh.bat 调用，使用 pythonw.exe 运行（无控制台窗口）。
错误写入 logs/ 下的日志文件，并用系统原生对话框提示用户。

启动只做两件事：设置 DLL 搜索路径、启动本地服务并打开浏览器。
onnxruntime 与 AI 版面模型的加载都在翻译线程里按需进行，不阻塞启动。
"""
import sys
import os
import subprocess
import traceback
from pathlib import Path
from datetime import datetime

APP_DIR = Path(__file__).parent
sys.path.insert(0, str(APP_DIR))   # python312._pth 只含 runtime 与 site-packages，这里补上安装目录（ui 包所在位置）

# pythonw.exe 没有控制台，sys.stdout/stderr 为 None，tqdm 等库写入时会崩溃
if sys.stdout is None:
    sys.stdout = open(os.devnull, "w", encoding="utf-8")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w", encoding="utf-8")

LOG_DIR = APP_DIR / "logs"
LOG_DIR.mkdir(exist_ok=True)
LOG_FILE = LOG_DIR / f"startup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"


def log(msg: str):
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}\n")


def show_error_dialog(title: str, message: str):
    """用系统原生对话框提示用户（Windows: MessageBox；macOS: osascript）。"""
    text = f"{message}\n\n日志文件: {LOG_FILE}"
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)
        except Exception:
            pass
    elif sys.platform == "darwin":
        try:
            safe_title = title.replace("\\", "\\\\").replace('"', '\\"')
            safe_text = text.replace("\\", "\\\\").replace('"', '\\"')
            subprocess.Popen(["osascript", "-e",
                              f'display alert "{safe_title}" message "{safe_text}" as critical'])
        except Exception:
            pass


def setup_native_dll_dirs():
    """在导入 onnxruntime 之前把程序自带的本机 DLL 目录加进搜索路径。

    - core/runtime、onnxruntime/capi：onnxruntime 的 pyd 依赖这些目录；
    - 预载 pikepdf 自带的 14.42 版 VC++ 运行库（msvcp140）：onnxruntime 1.21 需要较新的
      运行库，用户电脑上可能只有旧版，统一用安装包里这一份。

    这里只设置路径、装载 DLL，不导入 onnxruntime / onnx（导入和模型加载都在翻译线程里做）。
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
        for dll in ("msvcp140.dll", "msvcp140_1.dll"):
            p = os.path.join(crt_dir, dll)
            if os.path.isfile(p):
                ctypes.WinDLL(os.path.abspath(p))
        log(f"已载入安装包自带的 VC++ 运行库: {crt_dir}")
    except Exception as e:
        log(f"载入自带 VC++ 运行库失败（改用系统运行库）: {e}")


def main():
    log("=== pdf2zh 启动 ===")
    log(f"Python: {sys.version}")
    log(f"工作目录: {os.getcwd()}")

    setup_native_dll_dirs()

    try:
        log("导入 ui.app ...")
        from ui.app import main as run_app
        log("导入成功，启动本地服务 ...")
        code = run_app(sys.argv)
        log(f"服务退出，返回码 {code}")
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