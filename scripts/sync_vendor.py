# -*- coding: utf-8 -*-
"""把仓库 vendor/pdf2zh（本地补丁版）同步进当前 Python 环境的 site-packages。

启动脚本在创建虚拟环境并 pip 安装依赖后调用：
    .venv/bin/python scripts/sync_vendor.py
"""
from __future__ import annotations

import importlib
import shutil
import sys
import sysconfig
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    src = root / "vendor" / "pdf2zh"
    if not src.is_dir() or not (src / "__init__.py").is_file():
        print(f"[sync_vendor] 找不到 {src}", file=sys.stderr)
        return 1
    purelib = Path(sysconfig.get_paths()["purelib"])
    target = purelib / "pdf2zh"
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(src, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    importlib.invalidate_caches()
    for mod in list(sys.modules):
        if mod == "pdf2zh" or mod.startswith("pdf2zh."):
            del sys.modules[mod]
    importlib.import_module("pdf2zh.high_level")
    print(f"[sync_vendor] 已同步 pdf2zh -> {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())