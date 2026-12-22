# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec：把 pdf2zh 桌面版打成 macOS 的 pdf2zh.app（Windows 发行包不走 PyInstaller，用 scripts/build_env.ps1 装出的 core\\site-packages + _launcher.py）。

版本号取自 ui/version.py，与界面、config/app.json 同源。
"""
import os
import sys

from PyInstaller.utils.hooks import collect_all

project_dir = os.path.dirname(os.path.abspath(SPEC))
sys.path.insert(0, project_dir)
from ui.version import APP_VERSION  # noqa: E402

block_cipher = None

_bundles = []
for pkg in [
    "pdf2zh", "onnxruntime", "onnx", "requests", "peewee", "tenacity",
    "urllib3", "idna", "certifi", "charset_normalizer", "tqdm",
    "pdfminer", "openai", "numpy", "rapidocr_onnxruntime", "pyclipper", "shapely",
    "babeldoc", "huggingface_hub", "yaml",
]:
    try:
        _bundles.append(collect_all(pkg))
    except Exception:
        if pkg == "pdf2zh":
            raise RuntimeError(
                "找不到本地补丁版 pdf2zh：请确认已提交 vendor/pdf2zh 且构建脚本已同步到 site-packages"
            )
        _bundles.append(([], [], []))

datas = sum((b[0] for b in _bundles), [])
binaries = sum((b[1] for b in _bundles), [])
hiddenimports = sum((b[2] for b in _bundles), [])

_extra_datas = [
    (os.path.join(project_dir, "assets"), "assets"),
    (os.path.join(project_dir, "ui"), "ui"),
]
_app_json = os.path.join(project_dir, "config", "app.json")
if os.path.exists(_app_json):
    _extra_datas.append((_app_json, "config"))

a = Analysis(
    [os.path.join(project_dir, "_launcher.py")],
    pathex=[project_dir],
    binaries=binaries,
    datas=_extra_datas + datas,
    hiddenimports=[
        # 本项目
        "app_paths",
        "ui", "ui.app", "ui.main_window", "ui.theme", "ui.config", "ui.version",
        "ui.services", "ui.glossary", "ui.translate_worker", "ui.pages",
        "ui.pages.preview", "ui.pages.service_panel", "ui.pages.translate_page",
        # 界面框架
        "PyQt5", "PyQt5.QtWidgets", "PyQt5.QtCore", "PyQt5.QtGui", "PyQt5.QtNetwork", "PyQt5.sip",
        # 内置 pdf2zh
        "pdf2zh", "pdf2zh.high_level", "pdf2zh.doclayout", "pdf2zh.ocr_pipeline",
        "pdf2zh.toc_fix", "pdf2zh.net_policy", "pdf2zh.auto_glossary",
        "pdf2zh.output_util", "pdf2zh.converter",
        "pdf2zh.pdfinterp", "pdf2zh.translator", "pdf2zh.config", "pdf2zh.cache",
        # 翻译服务
        "requests", "openai",
        # 模型 / OCR
        "onnxruntime", "onnx", "numpy", "rapidocr_onnxruntime", "cv2",
        # 文档处理
        "fitz", "pymupdf", "pikepdf", "pdfminer", "lxml", "lxml.etree",
        "PIL", "PIL.Image",
        # 工具库
        "tenacity", "tqdm", "peewee", "regex", "filelock", "certifi",
        "charset_normalizer", "urllib3", "huggingface_hub",
    ] + hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch", "torchvision", "torchaudio", "spacy", "stanza",
        "ctranslate2", "argostranslate", "gradio", "gradio_client",
        "matplotlib", "scipy", "pandas", "pyarrow", "polars", "narwhals",
        "duckdb", "plotly", "tkinter", "_tkinter", "IPython", "jupyter",
        "pytest", "setuptools", "pip", "wheel", "sklearn", "scikit-learn",
        "h5py", "psycopg2", "numba", "llvmlite",
        # 界面已去掉的翻译服务 SDK
        "deepl", "azure", "tencentcloud", "ollama", "xinference_client",
    ],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

_icon = os.path.join(project_dir, "assets", "AppIcon.icns")
if not os.path.exists(_icon):
    _icon = None

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="pdf2zh",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=_icon,
)

coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, upx_exclude=[], name="pdf2zh")

app = BUNDLE(
    coll,
    name="pdf2zh.app",
    icon=_icon,
    bundle_identifier="com.aarongig.pdf2zh",
    info_plist={
        "CFBundleName": "pdf2zh",
        "CFBundleDisplayName": "pdf2zh-desktop",
        "CFBundleVersion": APP_VERSION,
        "CFBundleShortVersionString": APP_VERSION,
        "LSMinimumSystemVersion": "13.0",
        "NSHighResolutionCapable": True,
        "LSApplicationCategoryType": "public.app-category.productivity",
    },
)