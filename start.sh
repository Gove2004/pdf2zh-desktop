#!/usr/bin/env sh
set -e
cd "$(dirname "$0")"

PY=""
if command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
  PY="python3"
fi
if [ -z "$PY" ]; then
  echo "[pdf2zh] 找不到 Python 3.10 或更高版本，请先安装 Python 3（macOS 可用 Homebrew: brew install python）。" >&2
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "[pdf2zh] 正在创建虚拟环境 .venv ..."
  "$PY" -m venv .venv
fi
VPY=".venv/bin/python"

if [ ! -f ".venv/.deps-ok" ]; then
  REQ="requirements.txt"
  if [ "$(uname -s)" = "Darwin" ]; then
    REQ="requirements-macos.txt"
  fi
  echo "[pdf2zh] 首次运行，正在安装依赖（$REQ）..."
  "$VPY" -m pip install -r "$REQ"
  touch ".venv/.deps-ok"
fi

"$VPY" scripts/sync_vendor.py

echo "[pdf2zh] 正在启动本地网页界面 http://127.0.0.1:11224/"
echo "[pdf2zh] 按 Ctrl+C 退出。"
exec "$VPY" -m ui.app "$@"