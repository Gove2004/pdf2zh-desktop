#!/bin/bash
# 在 macOS 上构建 pdf2zh.app 并打包成 .dmg 安装包。
#
# 前提：macOS 13+（Apple Silicon 或 Intel）、Python 3.12（python3.12 或系统 python3）、Xcode Command Line Tools。
# 用法：在项目根目录执行  bash scripts/build_macos.sh
#   SKIP_INSTALL=1  bash scripts/build_macos.sh   已装好 requirements-macos.txt + pyinstaller 时跳过建虚拟环境和 pip 安装（CI 用）
# 产物：dist/pdf2zh.app 和 dist/pdf2zh-desktop-<版本号>-macos-<架构>.dmg
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
ARCH="$(uname -m)"

if [ "${SKIP_INSTALL:-0}" != "1" ]; then
    PY="${PYTHON:-python3}"
    VENV="$ROOT/.venv-macos"
    if ! command -v "$PY" >/dev/null 2>&1; then
        echo "找不到 Python：$PY（可用 PYTHON=/path/to/python3.12 bash scripts/build_macos.sh 指定）" >&2
        exit 1
    fi
    echo "==> 创建构建虚拟环境：$VENV"
    "$PY" -m venv "$VENV"
    # shellcheck disable=SC1091
    source "$VENV/bin/activate"
    python -m pip install --upgrade pip
    echo "==> 安装依赖（requirements.txt + pyinstaller）"
    python -m pip install -r "$ROOT/requirements-macos.txt" pyinstaller
fi

echo "==> 用 pdf2zh.spec 打包 pdf2zh.app"
python -m PyInstaller --noconfirm --clean "$ROOT/pdf2zh.spec"

APP="$ROOT/dist/pdf2zh.app"
if [ ! -d "$APP" ]; then
    echo "构建失败：没有生成 $APP" >&2
    exit 1
fi

# 本机签名（ad-hoc）：Apple Silicon 要求可执行文件至少有 ad-hoc 签名，否则会被系统直接终止
if command -v codesign >/dev/null 2>&1; then
    echo "==> ad-hoc 签名"
    codesign --force --deep --sign - "$APP"
fi

VERSION="$(python -c "import sys; sys.path.insert(0, '$ROOT'); from ui.version import APP_VERSION; print(APP_VERSION)")"
DMG="$ROOT/dist/pdf2zh-desktop-${VERSION}-macos-${ARCH}.dmg"

echo "==> 生成 DMG：$DMG"
rm -f "$DMG"
hdiutil create -volname "pdf2zh ${VERSION}" -srcfolder "$APP" -ov -format UDZO "$DMG"

echo "完成："
echo "  $APP"
echo "  $DMG"
echo "首次打开未签名应用：右键 pdf2zh.app 选「打开」，或在终端执行 xattr -dr com.apple.quarantine dist/pdf2zh.app"