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
    echo "==> 安装依赖（requirements-macos.txt + pyinstaller==6.10.0）"
    python -m pip install -r "$ROOT/requirements-macos.txt" "pyinstaller==6.10.0"
fi

echo "==> 同步本地补丁版 pdf2zh 到当前 Python 的 site-packages"
if [ ! -d "$ROOT/vendor/pdf2zh" ]; then
    echo "构建失败：缺少 vendor/pdf2zh（本地补丁版 pdf2zh 必须随仓库提交）" >&2
    exit 1
fi
SITE_DIR="$(python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')"
if [ -z "$SITE_DIR" ] || [ ! -d "$SITE_DIR" ]; then
    echo "构建失败：无法定位 site-packages（$SITE_DIR）" >&2
    exit 1
fi
rm -rf "$SITE_DIR/pdf2zh"
cp -R "$ROOT/vendor/pdf2zh" "$SITE_DIR/pdf2zh"
python -c "import pdf2zh.high_level, pdf2zh.translator, pdf2zh.net_policy; print('pdf2zh import ok')"

echo "==> 生成 config/app.json 并运行测试"
python "$ROOT/scripts/gen_app_json.py"
QT_QPA_PLATFORM=offscreen python -m unittest discover -s "$ROOT/tests" -q

echo "==> 用 pdf2zh.spec 打包 pdf2zh.app"
python -m PyInstaller --noconfirm --clean "$ROOT/pdf2zh.spec"

APP="$ROOT/dist/pdf2zh.app"
if [ ! -d "$APP" ]; then
    echo "构建失败：没有生成 $APP" >&2
    exit 1
fi

# 正式发布：设置 MACOS_SIGN_IDENTITY 使用 Developer ID Application 签名；未设置时退回 ad-hoc。
# 公证：额外设置 NOTARY_PROFILE（notarytool 的 keychain profile 名）后自动公证并装订。
if command -v codesign >/dev/null 2>&1; then
    if [ -n "${MACOS_SIGN_IDENTITY:-}" ]; then
        echo "==> 使用 Developer ID 签名：$MACOS_SIGN_IDENTITY"
        codesign --force --deep --options runtime --timestamp --sign "$MACOS_SIGN_IDENTITY" "$APP"
    else
        echo "==> 未设置 MACOS_SIGN_IDENTITY，使用 ad-hoc 签名（不可分发到其他 Mac）"
        codesign --force --deep --sign - "$APP"
    fi
fi

if [ -n "${NOTARY_PROFILE:-}" ]; then
    echo "==> 提交 Apple 公证"
    ZIP_FOR_NOTARY="$ROOT/dist/pdf2zh-notary.zip"
    /usr/bin/ditto -c -k --keepParent "$APP" "$ZIP_FOR_NOTARY"
    xcrun notarytool submit "$ZIP_FOR_NOTARY" --keychain-profile "$NOTARY_PROFILE" --wait
    xcrun stapler staple "$APP"
    rm -f "$ZIP_FOR_NOTARY"
fi

VERSION="$(python -c "import sys; sys.path.insert(0, '$ROOT'); from ui.version import APP_VERSION; print(APP_VERSION)")"
DMG="$ROOT/dist/pdf2zh-desktop-${VERSION}-macos-${ARCH}.dmg"

echo "==> 生成 DMG：$DMG"
rm -f "$DMG"
hdiutil create -volname "pdf2zh ${VERSION}" -srcfolder "$APP" -ov -format UDZO "$DMG"
if command -v shasum >/dev/null 2>&1; then
    (cd "$ROOT/dist" && shasum -a 256 "$(basename "$DMG")" > "$(basename "$DMG").sha256")
fi

echo "完成："
echo "  $APP"
echo "  $DMG"
if [ -z "${MACOS_SIGN_IDENTITY:-}" ]; then
    echo "首次打开未签名应用：右键 pdf2zh.app 选「打开」，或在终端执行 xattr -dr com.apple.quarantine dist/pdf2zh.app"
else
    echo "已使用 Developer ID 签名${NOTARY_PROFILE:+并完成公证}。"
fi