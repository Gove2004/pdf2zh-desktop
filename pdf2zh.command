#!/bin/bash
# pdf2zh for Mac — 双击启动
# 首次运行会在 ~/.pdf2zh-desktop-venv 创建虚拟环境并按 requirements-macos.txt 安装依赖（需要联网，几分钟）。
# 之后每次直接启动本地服务并用默认浏览器打开界面。
set -e
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
    echo "未找到 python3，请先安装 Python 3.10 或更新版本：https://www.python.org/downloads/"
    echo "按回车键退出..."
    read -r _
    exit 1
fi

VENV="${PDF2ZH_VENV:-$HOME/.pdf2zh-desktop-venv}"
if [ ! -x "$VENV/bin/python" ]; then
    echo "首次运行：创建虚拟环境 $VENV ..."
    "$PY" -m venv "$VENV"
fi

MARK="$VENV/.deps-ok"
if [ ! -f "$MARK" ] || [ "requirements-macos.txt" -nt "$MARK" ]; then
    echo "安装依赖（首次需要几分钟）..."
    "$VENV/bin/python" -m pip install --upgrade pip
    "$VENV/bin/python" -m pip install -r requirements-macos.txt
    touch "$MARK"
fi

exec "$VENV/bin/python" _launcher.py "$@"
