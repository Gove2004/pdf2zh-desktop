# -*- coding: utf-8 -*-
"""输出脱敏后的运行环境摘要，供 diagnostic.bat 嵌入诊断报告。

只读取路径、大小、非敏感配置项；绝不打印 API Key / Base URL / 模型名等值。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import app_paths  # noqa: E402
from ui.version import APP_NAME, APP_VERSION as VERSION  # noqa: E402

SENSITIVE_TOKENS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "URL", "MODEL")
SAFE_FIELDS = (
    "service", "lang_from", "lang_to", "page_range", "threads", "chunk_enabled",
    "chunk_size", "chunk_delay", "skip_subset_fonts", "ignore_cache", "auto_glossary",
    "scan_mode", "ocr_mode", "translate_tables", "translate_figures", "dark_mode",
    "auto_open",
)


def _dir_size(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    total = 0
    count = 0
    try:
        for root, _dirs, files in os.walk(path):
            for name in files:
                p = Path(root) / name
                try:
                    total += p.stat().st_size
                    count += 1
                except OSError:
                    pass
    except OSError:
        pass
    return total, count


def _fmt_size(n: int) -> str:
    size = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _cache_dir() -> Path:
    env = os.environ.get("PDF2ZH_CACHE_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "pdf2zh"


def _ocr_model_dir() -> Path:
    return Path.home() / ".pdf2zh_ocr_models"


def _site_config_file() -> Path:
    env = os.environ.get("PDF2ZH_CONFIG_DIR")
    if env:
        return Path(env).expanduser() / "config.json"
    return Path.home() / ".config" / "PDFMathTranslate" / "config.json"


def _is_sensitive(key: str) -> bool:
    up = str(key).upper()
    return any(tok in up for tok in SENSITIVE_TOKENS)


def _version_from_app_json() -> str:
    p = app_paths.resource_path("config", "app.json")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return ""
        app_block = data.get("app")
        if isinstance(app_block, dict) and app_block.get("version"):
            return str(app_block.get("version"))
        return str(data.get("version") or "")
    except Exception:
        return ""


def _sanitized_config(path: Path) -> list[str]:
    lines = []
    if not path.exists():
        return ["用户配置: 未创建（全部使用默认值）"]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return ["用户配置: 格式异常（非 JSON 对象）"]
    except Exception:
        return ["用户配置: 解析失败（文件可能损坏，程序会自动备份为 .broken.json）"]
    lines.append(f"用户配置: {path}")
    picked = []
    for k in SAFE_FIELDS:
        if k in data:
            val = data[k]
            if isinstance(val, str) and len(val) > 80:
                val = val[:80] + "…"
            picked.append(f"{k}={val!r}")
    lines.append("  选项: " + (", ".join(picked) if picked else "(未设置)"))
    api = data.get("api_configs")
    if isinstance(api, dict) and api:
        masked = [f"{k}=已设置" if not _is_sensitive(k) else f"{k}=已加密/已设置"
                  for k in sorted(api.keys())]
        lines.append("  API 字段(仅列键名，不打印值): " + ", ".join(masked))
    else:
        lines.append("  API 字段: 未设置")
    return lines


def main() -> int:
    print(f"应用: {APP_NAME} {VERSION}")
    app_json_ver = _version_from_app_json()
    if app_json_ver:
        match = "一致" if app_json_ver == VERSION else "不一致"
        print(f"config/app.json 版本: {app_json_ver}（与 ui/version.py {match}）")
    else:
        print("config/app.json: 缺失或无法解析")

    print(f"程序目录: {app_paths.application_dir()}")
    print(f"资源目录: {app_paths.resource_roots()[0]}")
    print(f"可写数据根目录: {app_paths.data_root()}")
    print(f"当前可写根: {app_paths.writable_root()}")
    print(f"输出目录: {app_paths.output_dir()}")
    print(f"日志目录: {app_paths.logs_dir()}")
    print(f"配置文件: {app_paths.config_file()}")

    out_size, out_n = _dir_size(app_paths.output_dir())
    print(f"输出目录体积: {_fmt_size(out_size)}（{out_n} 个文件）")
    log_size, log_n = _dir_size(app_paths.logs_dir())
    print(f"日志目录体积: {_fmt_size(log_size)}（{log_n} 个文件）")
    cache = _cache_dir()
    c_size, c_n = _dir_size(cache)
    db = cache / "cache.v1.db"
    print(f"翻译缓存目录: {cache} — {_fmt_size(c_size)}（{c_n} 个文件，"
          f"cache.v1.db {'存在' if db.exists() else '不存在'}）")
    ocr = _ocr_model_dir()
    print(f"OCR 模型目录: {ocr} — {'存在' if ocr.exists() else '未下载'}")
    site_cfg = _site_config_file()
    if site_cfg.exists():
        print(f"pdf2zh 库配置: 存在（{_fmt_size(site_cfg.stat().st_size)}）")
    else:
        print("pdf2zh 库配置: 不存在")

    print("── 用户配置（已脱敏）──")
    for line in _sanitized_config(app_paths.config_file()):
        print(line)

    try:
        usage = shutil.disk_usage(str(app_paths.data_root()))
        print(f"数据盘剩余空间: {_fmt_size(usage.free)} / {_fmt_size(usage.total)}")
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())