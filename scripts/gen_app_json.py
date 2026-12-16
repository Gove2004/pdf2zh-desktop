# -*- coding: utf-8 -*-
r"""从 ui/version.py 生成 config/app.json。

build_env.ps1 在装完依赖后调用；也可单独运行：
    core\runtime\python.exe scripts\gen_app_json.py
"""
import json
import os
import sys

PROJECT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_DIR)

from ui.version import APP_NAME, APP_TITLE, APP_VERSION  # noqa: E402


def main() -> int:
    data = {
        "app": {
            "name": APP_NAME,
            "title": APP_TITLE,
            "version": APP_VERSION,
        },
    }
    out_dir = os.path.join(PROJECT_DIR, "config")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, "app.json")
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"已生成 {out_path} ({APP_NAME} {APP_VERSION})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())