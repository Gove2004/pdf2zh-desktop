# -*- coding: utf-8 -*-
"""发布前静态与本地环境自检（不联网、不安装依赖）。

用法：
    core\\runtime\\python.exe scripts\\verify_release.py
    core\\runtime\\python.exe scripts\\verify_release.py --require-core
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ui.version import APP_NAME, APP_VERSION  # noqa: E402

REQUIRED_FILES = [
    "LICENSE", "THIRD_PARTY_NOTICES.md", "CHANGELOG.md",
    "_launcher.py", "app_paths.py", "pdf2zh.bat", "pdf2zh.vbs", "install.bat",
    "uninstall.bat", "diagnostic.bat", "pdf2zh.spec",
    "ui/app.py", "ui/main_window.py", "ui/config.py", "ui/theme.py", "ui/version.py",
    "ui/services.py", "ui/glossary.py", "ui/translate_worker.py",
    "ui/pages/translate_page.py", "ui/pages/preview.py", "ui/pages/service_panel.py",
    "assets/doclayout_yolo.onnx", "assets/SourceHanSerifCN-Regular.ttf",
    "assets/icon.ico", "assets/icon.png", "assets/app_icon.png", "assets/AppIcon.icns",
    "scripts/gen_app_json.py", "scripts/build_env.ps1", "scripts/build_macos.sh",
    "scripts/build_launcher_exe.ps1", "scripts/win_launcher.py", "scripts/diag_summary.py",
    "vendor/README.md", "vendor/pdf2zh/__init__.py",
    "requirements.in", "requirements.txt", "requirements-macos.txt",
]
REQUIRED_CORE = [
    "core/runtime/python.exe", "core/runtime/pythonw.exe",
    "core/site-packages/PyQt5/__init__.py",
    "core/site-packages/pdf2zh/__init__.py",
    "core/site-packages/onnxruntime/__init__.py",
    "core/site-packages/rapidocr_onnxruntime/__init__.py",
    "core/site-packages/pikepdf/__init__.py",
    "core/site-packages/fitz/__init__.py",
    "core/site-packages/babeldoc/__init__.py",
]
ALLOWED_REQ_DIFFS = {"opencv-python-headless", "pyqt5-qt5"}


def _parse_req(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("-"):
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;]+)", line)
        if m:
            pins[m.group(1).lower().replace("_", "-")] = m.group(2)
    return pins


def check(require_core: bool) -> list[str]:
    errors: list[str] = []
    for rel in REQUIRED_FILES:
        if not (ROOT / rel).is_file():
            errors.append(f"缺少文件：{rel}")

    model = ROOT / "assets/doclayout_yolo.onnx"
    if model.is_file() and model.stat().st_size < 1_000_000:
        errors.append(f"版面模型文件异常偏小：{model.stat().st_size} 字节")

    app_json = ROOT / "config/app.json"
    if not app_json.is_file():
        errors.append("缺少 config/app.json，请先运行 scripts/gen_app_json.py")
    else:
        try:
            data = json.loads(app_json.read_text(encoding="utf-8"))
            version = (data.get("app") or {}).get("version") if isinstance(data, dict) else None
            name = (data.get("app") or {}).get("name") if isinstance(data, dict) else None
            if version != APP_VERSION:
                errors.append(f"config/app.json 版本 {version!r} 与 ui/version.py {APP_VERSION!r} 不一致")
            if name != APP_NAME:
                errors.append(f"config/app.json 名称 {name!r} 与 ui/version.py {APP_NAME!r} 不一致")
        except Exception as e:
            errors.append(f"config/app.json 无法解析：{e}")

    # vendor 与 core 中已同步的 pdf2zh 必须逐字节一致
    vendor_dir = ROOT / "vendor/pdf2zh"
    core_pkg = ROOT / "core/site-packages/pdf2zh"
    if vendor_dir.is_dir():
        for src in sorted(vendor_dir.glob("*.py")):
            dst = core_pkg / src.name
            if dst.is_file():
                if src.read_bytes() != dst.read_bytes():
                    errors.append(f"vendor/pdf2zh 与 core 不同步：{src.name}（请运行构建脚本或重新同步）")
            elif core_pkg.is_dir():
                errors.append(f"core/site-packages/pdf2zh 缺少：{src.name}")
        if core_pkg.is_dir():
            extra = [p.name for p in core_pkg.glob("*.py") if not (vendor_dir / p.name).is_file()]
            if extra:
                errors.append(f"core/site-packages/pdf2zh 有不属于 vendor 的模块：{', '.join(extra)}")

    core_exists = (ROOT / "core").is_dir()
    if require_core or core_exists:
        for rel in REQUIRED_CORE:
            if not (ROOT / rel).is_file():
                errors.append(f"缺少运行时文件：{rel}")

    # Windows / macOS 锁清单：除平台差异外的共享包版本必须一致
    txt = _parse_req(ROOT / "requirements.txt")
    mac = _parse_req(ROOT / "requirements-macos.txt")
    for name in sorted(set(txt) & set(mac)):
        if name in ALLOWED_REQ_DIFFS:
            continue
        if txt[name] != mac[name]:
            errors.append(f"requirements.txt 与 requirements-macos.txt 版本不一致：{name} {txt[name]} vs {mac[name]}")
    print(f"[信息] requirements.txt {len(txt)} 个锁定包，requirements-macos.txt {len(mac)} 个；"
          f"平台差异白名单：{', '.join(sorted(ALLOWED_REQ_DIFFS))}")

    # 已安装依赖版本与 requirements.txt 核对（core 存在时）
    if core_exists:
        try:
            import importlib.metadata as md
            mismatched = []
            missing = []
            for name, version in sorted(txt.items()):
                try:
                    installed = md.version(name)
                except md.PackageNotFoundError:
                    missing.append(name)
                    continue
                if installed != version:
                    mismatched.append(f"{name}: 要求 {version}，实际 {installed}")
            if missing:
                print(f"[警告] site-packages 未发现这些锁定包（可能名称/平台差异）：{', '.join(missing[:10])}")
            if mismatched:
                errors.append("已安装依赖版本与 requirements.txt 不一致：" + "; ".join(mismatched[:8]))
        except Exception as e:
            print(f"[警告] 无法核对已安装依赖版本：{e}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-core", action="store_true", help="必须存在 core/runtime 与核心依赖")
    args = parser.parse_args()
    errors = check(args.require_core)
    if errors:
        print("发布自检失败：")
        for e in errors:
            print(f"  - {e}")
        return 1
    print(f"发布自检通过：{APP_NAME} {APP_VERSION}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())