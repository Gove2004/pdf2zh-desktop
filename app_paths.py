# -*- coding: utf-8 -*-
"""项目资源、可写目录与用户的统一路径解析（仅依赖标准库）。

Windows 便携安装：安装目录可写时继续沿用 logs/、pdf2zh_files/；
安装目录只读（如 Program Files、只读介质）时自动回退到 %LOCALAPPDATA%\\pdf2zh。
macOS：可写数据统一放到 ~/Library/Application Support/pdf2zh，避免写 .app 包体与依赖 CWD。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path


def application_dir() -> Path:
    """程序所在目录：开发态是仓库根目录；打包态尽量指回可执行文件所在目录。"""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        if sys.platform == "darwin":
            # .app/Contents/MacOS/pdf2zh -> .app/Contents
            if exe.parent.name == "MacOS" and exe.parent.parent.name == "Contents":
                return exe.parent.parent
            return exe.parent
        return exe.parent
    return Path(__file__).resolve().parent


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name)
    if value:
        return Path(value).expanduser().resolve()
    return None


def resource_roots() -> list[Path]:
    """按优先级返回可能的只读资源根目录。"""
    roots: list[Path] = []
    env = _env_path("PDF2ZH_RESOURCE_DIR")
    if env is not None:
        roots.append(env)

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        m = Path(meipass)
        roots.extend([m, m / "Resources", m.parent / "Resources", m.parent])

    app = application_dir()
    roots.extend([app, app / "Resources", app / "_internal", app.parent])
    # 去重并保持顺序
    unique: list[Path] = []
    seen: set[str] = set()
    for r in roots:
        key = str(r)
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique


def resource_path(*parts: str) -> Path:
    """查找只读资源（assets 等），打包布局与开发布局均可命中。"""
    for root in resource_roots():
        candidate = root.joinpath(*parts)
        if candidate.exists():
            return candidate
    return application_dir().joinpath(*parts)


def asset_dir() -> Path:
    """返回 assets 目录；即使目录不存在也返回开发布局下的默认位置。"""
    for root in resource_roots():
        for name in ("assets",):
            candidate = root / name
            if candidate.is_dir():
                return candidate
    return application_dir() / "assets"


def data_root() -> Path:
    """平台对应的用户可写数据目录。可用 PDF2ZH_DATA_DIR 覆盖（测试/便携场景）。"""
    env = _env_path("PDF2ZH_DATA_DIR")
    if env is not None:
        return env
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "pdf2zh"
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local) / "pdf2zh"
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(xdg) / "pdf2zh"


def _dir_writable(path: Path) -> bool:
    try:
        if not path.is_dir():
            return False
        return os.access(str(path), os.W_OK)
    except OSError:
        return False


def writable_root() -> Path:
    """Windows 便携目录优先；macOS 与只读安装目录回退到用户数据目录。"""
    env = _env_path("PDF2ZH_DATA_DIR")
    if env is not None:
        return env
    if sys.platform != "darwin":
        app = application_dir()
        if _dir_writable(app):
            return app
    return data_root()


def logs_dir() -> Path:
    env = _env_path("PDF2ZH_LOGS_DIR")
    path = env if env is not None else writable_root() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def output_dir() -> Path:
    env = _env_path("PDF2ZH_OUTPUT_DIR")
    if env is not None:
        env.mkdir(parents=True, exist_ok=True)
        return env
    path = writable_root() / "pdf2zh_files"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_file() -> Path:
    """GUI 配置：沿用旧版 ~/pdf2zh_gui_config.json，可用 PDF2ZH_CONFIG_FILE 覆盖。"""
    env = _env_path("PDF2ZH_CONFIG_FILE")
    if env is not None:
        return env
    return Path.home() / "pdf2zh_gui_config.json"