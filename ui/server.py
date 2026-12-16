# -*- coding: utf-8 -*-
"""本地 HTTP 服务 + 浏览器界面后端。

只监听 127.0.0.1，由 ui/app.py 启动后用系统默认浏览器打开。
职责：静态页面、配置读写、PDF 上传与渲染、翻译任务调度（线程跑 translate_worker.translate_one）、
输出文件下载/打开。不依赖任何 GUI 框架。
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from urllib.parse import parse_qs, quote, unquote, urlparse

import fitz

from ui.config import UserConfigManager
from ui.translate_worker import (
    OUTPUT_DIR, OUTPUT_MODES, WORKER_STACK_SIZE, get_translator_class,
    parse_page_range, raise_for_net, translate_one,
)
from ui.version import APP_NAME, APP_TITLE, APP_VERSION

WEB_DIR = Path(__file__).resolve().parent / "web"
UPLOAD_DIR = OUTPUT_DIR / "uploads"

# 翻译服务（显示名 → (翻译器类名, 说明)）。只有 Bing、Google、AI（AI = OpenAI 兼容接口）。
SERVICES = {
    "Bing": ("BingTranslator", "免费，国内可直连"),
    "Google": ("GoogleTranslator", "免费，需要能访问 Google"),
    "AI": ("OpenAIlikedTranslator", "OpenAI 兼容接口，填 API 地址、密钥、模型"),
}

# 旧配置里的服务名 → 现在的名字（升级后不丢服务选择）
SERVICE_ALIASES = {
    "OpenAI 兼容格式": "AI",
    "DeepSeek": "AI",
    "OpenAI": "AI",
    "Gemini": "AI",
}

# 各服务需要用户填写的字段（env 名 → 占位提示），顺序即界面从上到下的顺序。
SERVICE_ENVS = {
    "Bing": {},
    "Google": {},
    "AI": {
        "OPENAILIKED_BASE_URL": "https://…/v1",
        "OPENAILIKED_API_KEY": "",
        "OPENAILIKED_MODEL": "例如 deepseek-chat、gpt-4o-mini",
    },
}

LANG_MAP = {
    "自动识别": "auto", "简体中文": "zh", "繁体中文": "zh-TW", "English": "en",
    "Japanese": "ja", "Korean": "ko", "French": "fr", "German": "de", "Russian": "ru",
    "Spanish": "es", "Italian": "it", "Portuguese": "pt", "Arabic": "ar",
    "Turkish": "tr", "Thai": "th", "Vietnamese": "vi", "Indonesian": "id",
    "Malay": "ms", "Hindi": "hi", "Dutch": "nl", "Polish": "pl", "Swedish": "sv",
}

PAGE_OPTIONS = ["全部页面", "仅首页", "前5页", "自定义"]

DEFAULT_CONFIG = {
    "service": "Bing",
    "lang_from": "English",
    "lang_to": "简体中文",
    "page_range": "全部页面",
    "output_mode": "双语并排",
    "threads": 4,
    "skip_subset_fonts": False,
    "ignore_cache": False,
    "auto_glossary": False,
    "auto_open": True,
    "chunk_enabled": False,
    "chunk_size": 50,
    "chunk_delay": 10,
    "scan_mode": False,
    "ocr_mode": False,
    "translate_tables": False,
    "translate_figures": False,
    "vfont": "",
    "prompt": "",
    "glossary": "",
    "dark_mode": False,
    "api_configs": {},
}


def friendly_env(env_name: str) -> str:
    if env_name.endswith("_API_KEY"):
        return "API 密钥"
    if env_name.endswith("_BASE_URL"):
        return "API 地址"
    if env_name.endswith("_MODEL"):
        return "模型"
    return env_name


# ──────────────────────────────────────────────────────────────
#  全局状态
# ──────────────────────────────────────────────────────────────
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.files = OrderedDict()          # file_id -> {id, name, path, pages, sizes, encrypted, autos}
        self.pending = []                   # 外部（命令行/二次启动）传进来的 file_id，等前端取走
        self.outputs = {}                   # token -> 输出文件绝对路径
        self.job = self._idle_job()
        self.cancel_flag = False
        self.worker_thread = None
        self.page_cache = OrderedDict()     # (file_id, page, width) -> png bytes
        self.page_cache_bytes = 0

    @staticmethod
    def _idle_job():
        return {
            "id": 0, "state": "idle", "progress": 0, "desc": "",
            "error": "", "outputs": {}, "result": None,
            "ok": 0, "fail": 0, "done_files": [],
            "batch": {"index": 0, "total": 0, "name": ""},
        }


STATE = State()
PAGE_CACHE_LIMIT = 160 * 1024 * 1024


def _public_file(meta: dict) -> dict:
    return {k: meta[k] for k in ("id", "name", "pages", "sizes", "autos")}


def _norm_upload_name(name: str) -> str:
    name = os.path.basename(name or "document.pdf")
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    return name


def _analyze_pdf(path: str, name: str) -> dict:
    """打开 PDF 并探测：纯扫描件 / 扫描版（大图+隐藏文字层）/ 页数较多。"""
    doc = fitz.open(path)
    try:
        if doc.is_encrypted:
            raise ValueError("PDF 文件已加密，无法翻译")
        n = doc.page_count
        sizes = []
        for i in range(n):
            r = doc[i].rect
            sizes.append([round(r.width, 2), round(r.height, 2)])
        n_check = min(5, n)
        text_pages = 0
        image_text_pages = 0
        for i in range(n_check):
            page = doc[i]
            if len((page.get_text() or "").strip()) > 30:
                text_pages += 1
            try:
                area = page.rect.width * page.rect.height
                big = any((bb["bbox"][2] - bb["bbox"][0]) * (bb["bbox"][3] - bb["bbox"][1]) > area * 0.5
                          for bb in page.get_image_info()) if area > 0 else False
                cont = page.read_contents() or b""
                if big and (b" 3 Tr" in cont or b"\n3 Tr" in cont):
                    image_text_pages += 1
            except Exception:
                pass
        autos = {
            "ocr": bool(n_check and text_pages == 0),
            "scan": bool(n_check and text_pages > 0 and image_text_pages >= n_check * 0.6),
            "chunk": n > 50,
        }
    finally:
        doc.close()
    return {"id": uuid.uuid4().hex, "name": name, "path": os.path.abspath(path),
            "pages": n, "sizes": sizes, "encrypted": False, "autos": autos}


def register_upload_file(src_path: str, name: str) -> dict:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    dest = UPLOAD_DIR / f"{uuid.uuid4().hex}.pdf"
    with open(src_path, "rb") as fi, open(dest, "wb") as fo:
        while True:
            buf = fi.read(1024 * 1024)
            if not buf:
                break
            fo.write(buf)
    meta = _analyze_pdf(str(dest), _norm_upload_name(name))
    return meta


def ingest_paths(paths: list) -> list:
    """把已有本地 PDF 复制进上传目录并登记，返回 file_id 列表（供外部/命令行调用）。"""
    ids = []
    for p in paths:
        if not p.lower().endswith(".pdf") or not os.path.isfile(p):
            continue
        try:
            meta = register_upload_file(p, os.path.basename(p))
        except Exception:
            continue
        with STATE.lock:
            STATE.files[meta["id"]] = meta
            STATE.pending.append(meta["id"])
        ids.append(meta["id"])
    return ids


def _render_page_png(file_id: str, page: int, width: int) -> bytes:
    key = (file_id, page, width)
    with STATE.lock:
        data = STATE.page_cache.get(key)
        if data is not None:
            STATE.page_cache.move_to_end(key)
            return data
    with STATE.lock:
        meta = STATE.files.get(file_id)
    if not meta:
        raise KeyError("文件不存在")
    if page < 0 or page >= meta["pages"]:
        raise KeyError("页码超出范围")
    width = max(40, min(2400, int(width)))
    doc = fitz.open(meta["path"])
    try:
        p = doc[page]
        scale = width / max(1.0, p.rect.width)
        pix = p.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
        data = pix.tobytes("png")
    finally:
        doc.close()
    with STATE.lock:
        STATE.page_cache[key] = data
        STATE.page_cache_bytes += len(data)
        while STATE.page_cache_bytes > PAGE_CACHE_LIMIT and STATE.page_cache:
            _, old = STATE.page_cache.popitem(last=False)
            STATE.page_cache_bytes -= len(old)
    return data


# ──────────────────────────────────────────────────────────────
#  配置
# ──────────────────────────────────────────────────────────────
def load_public_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    saved = UserConfigManager.load_config() or {}
    for k in cfg:
        if k in saved:
            cfg[k] = saved[k]
    service = SERVICE_ALIASES.get(str(cfg.get("service", "")), str(cfg.get("service", "")))
    cfg["service"] = service if service in SERVICES else "Bing"
    if cfg.get("lang_from") not in LANG_MAP:
        cfg["lang_from"] = DEFAULT_CONFIG["lang_from"]
    if cfg.get("lang_to") not in LANG_MAP:
        cfg["lang_to"] = DEFAULT_CONFIG["lang_to"]
    if cfg.get("page_range") not in PAGE_OPTIONS:
        cfg["page_range"] = "全部页面"
    if cfg.get("output_mode") not in OUTPUT_MODES:
        cfg["output_mode"] = "双语并排"
    api = {}
    for env_name in SERVICE_ENVS["AI"]:
        api[env_name] = UserConfigManager.get_api_value(env_name, "")
    cfg["api"] = api
    cfg.pop("api_configs", None)
    return cfg


def save_public_config(data: dict) -> dict:
    """把前端发来的设置合并写回 ~/pdf2zh_gui_config.json（未出现的键保持原值）。"""
    saved = UserConfigManager.load_config() or {}
    api_configs = dict(saved.get("api_configs") or {})
    if isinstance(data.get("api"), dict):
        for env_name in SERVICE_ENVS["AI"]:
            if env_name in data["api"]:
                value = str(data["api"][env_name] or "").strip()
                if value:
                    api_configs[env_name] = UserConfigManager.encode_sensitive(value)
                else:
                    api_configs.pop(env_name, None)
    scalar_keys = ("service", "lang_from", "lang_to", "page_range", "output_mode", "threads",
                   "skip_subset_fonts", "ignore_cache", "auto_glossary", "auto_open",
                   "chunk_enabled", "chunk_size", "chunk_delay", "scan_mode", "ocr_mode",
                   "translate_tables", "translate_figures", "vfont", "prompt", "glossary",
                   "dark_mode")
    for k in scalar_keys:
        if k in data:
            saved[k] = data[k]
    saved["api_configs"] = api_configs
    UserConfigManager.save_config(saved)
    return {"ok": True}


# ──────────────────────────────────────────────────────────────
#  翻译任务
# ──────────────────────────────────────────────────────────────
def _output_entry(path: str) -> dict:
    token = uuid.uuid4().hex
    abs_path = os.path.abspath(path)
    with STATE.lock:
        STATE.outputs[token] = abs_path
    return {"token": token, "name": os.path.basename(abs_path),
            "url": f"/api/download/{token}", "open": f"/api/open/{token}"}


def _open_with_default_app(path: str):
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def _start_job(files: list, params: dict):
    def run():
        total = len(files)
        ok = fail = 0
        with STATE.lock:
            STATE.job.update({"state": "running", "progress": 0, "desc": "正在准备…", "error": "",
                              "outputs": {}, "ok": 0, "fail": 0, "done_files": [],
                              "batch": {"index": 0, "total": total, "name": ""}})

        def emit(pct, desc):
            with STATE.lock:
                STATE.job["progress"] = max(0, min(100, int(pct)))
                if desc:
                    STATE.job["desc"] = desc

        for i, meta in enumerate(files, 1):
            name = meta["name"]
            with STATE.lock:
                if STATE.cancel_flag:
                    break
                STATE.job["batch"] = {"index": i, "total": total, "name": name}
                if total > 1:
                    STATE.job["desc"] = f"正在翻译 {i}/{total}：{name}"
            p = dict(params)
            p["file_path"] = meta["path"]
            try:
                result = translate_one(p, emit, lambda: STATE.cancel_flag)
                outputs = {}
                for kind in ("mono", "dual", "side_by_side"):
                    path = (result or {}).get(kind)
                    if path and os.path.exists(path):
                        outputs[kind] = _output_entry(path)
                ok += 1
                with STATE.lock:
                    STATE.job["outputs"] = outputs
                    STATE.job["done_files"].append({"name": name, "ok": True, "error": ""})
                    STATE.job["ok"] = ok
                if params.get("auto_open") and outputs:
                    for kind in ("dual", "mono", "side_by_side"):
                        if kind in outputs:
                            try:
                                _open_with_default_app(STATE.outputs[outputs[kind]["token"]])
                            except Exception:
                                pass
                            break
            except BaseException as e:  # noqa: BLE001
                if isinstance(e, SystemExit):
                    e = RuntimeError("模型加载进程异常退出")
                if isinstance(e, asyncio.CancelledError) and STATE.cancel_flag:
                    with STATE.lock:
                        STATE.job["state"] = "cancelled"
                        STATE.job["desc"] = "已取消"
                    return
                # 不是用户点的取消，却抛了 CancelledError：多半是 net_policy 因永久错误/大面积失败主动中止
                msg = raise_for_net(e)
                if isinstance(e, asyncio.CancelledError):
                    try:
                        from pdf2zh import net_policy
                        ns = net_policy.get_state()
                        if getattr(ns, "aborted", False) and ns.abort_reason:
                            msg = ns.abort_reason
                    except Exception:
                        pass
                fail += 1
                with STATE.lock:
                    STATE.job["fail"] = fail
                    STATE.job["done_files"].append({"name": name, "ok": False, "error": msg})
                    if total == 1:
                        STATE.job["state"] = "error"
                        STATE.job["error"] = msg
                        STATE.job["desc"] = "翻译失败"
                if total == 1:
                    return
        with STATE.lock:
            if STATE.cancel_flag:
                STATE.job["state"] = "cancelled"
                STATE.job["desc"] = "已取消"
            else:
                STATE.job["state"] = "done"
                STATE.job["progress"] = 100
                if total > 1:
                    STATE.job["desc"] = f"批量翻译完成：成功 {ok} 个，失败 {fail} 个"
                elif fail == 0:
                    STATE.job["desc"] = "翻译完成"

    with STATE.lock:
        STATE.cancel_flag = False
        STATE.job = STATE._idle_job()
        STATE.job.update({"id": int(time.time() * 1000), "state": "running",
                          "desc": "正在准备…", "batch": {"index": 0, "total": len(files), "name": ""}})
    # 翻译大文档递归较深，给工作线程更大的栈（虚拟地址预留，不占物理内存）
    try:
        threading.stack_size(WORKER_STACK_SIZE)
    except (ValueError, RuntimeError):
        pass
    t = threading.Thread(target=run, name="translate-worker", daemon=True)
    STATE.worker_thread = t
    t.start()


def _build_translate_params(body: dict) -> tuple:
    """校验前端参数，返回 (files_meta_list, params) ；出错抛 ValueError。"""
    file_ids = body.get("fileIds") or []
    with STATE.lock:
        files = [STATE.files[i] for i in file_ids if i in STATE.files]
    if not files:
        raise ValueError("请先添加 PDF 文件")
    service = body.get("service") or "Bing"
    if service not in SERVICES:
        raise ValueError("未知的翻译服务")
    cls_name = SERVICES[service][0]
    tr_cls = get_translator_class(cls_name)
    if not tr_cls:
        raise ValueError(f"无法加载翻译器：{cls_name}")
    lang_from = LANG_MAP.get(body.get("langFrom") or "", None)
    lang_to = LANG_MAP.get(body.get("langTo") or "", None)
    if not lang_from or not lang_to:
        raise ValueError("语言参数不对")
    problems = []
    if lang_from == lang_to:
        problems.append("源语言和目标语言相同")
    envs = body.get("envs") or {}
    for env_name in SERVICE_ENVS.get(service, {}):
        if "KEY" in env_name.upper() and not str(envs.get(env_name) or "").strip():
            problems.append("API 密钥未填写")
    # 重新检查是否加密/损坏
    for meta in files:
        try:
            doc = fitz.open(meta["path"])
            if doc.is_encrypted:
                problems.append(f"{meta['name']} 已加密，无法翻译")
            doc.close()
        except Exception:
            problems.append(f"{meta['name']} 可能已损坏")
    if problems:
        raise ValueError("发现以下问题：\n" + "\n".join(f"· {p}" for p in problems))

    page_choice = body.get("pageChoice") or "全部页面"
    pages = None
    if page_choice == "仅首页":
        pages = [0]
    elif page_choice == "前5页":
        pages = list(range(5))
    elif page_choice == "自定义":
        text = (body.get("customPages") or "").strip()
        if text:
            try:
                pages = parse_page_range(text) or None
            except Exception:
                raise ValueError("页码范围格式不对，请按「1-5, 8, 10-12」的格式填写")
    output_mode_name = body.get("outputMode") or "双语并排"
    output_mode = OUTPUT_MODES.get(output_mode_name)
    if output_mode is None:
        raise ValueError("输出格式不对")
    prompt_text = (body.get("prompt") or "").strip()
    glossary = {}
    for line in (body.get("glossary") or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        src, _, dst = line.partition("=")
        if src.strip() and dst.strip():
            glossary[src.strip()] = dst.strip()

    params = {
        "translator": tr_cls,
        "lang_from": lang_from,
        "lang_to": lang_to,
        "pages": pages,
        "threads": int(body.get("threads") or 4),
        "envs": {k: str(v).strip() for k, v in envs.items() if str(v).strip()},
        "prompt": Template(prompt_text) if prompt_text else None,
        "skip_subset_fonts": bool(body.get("skipFonts")),
        "auto_glossary": bool(body.get("autoGlossary")),
        "ignore_cache": bool(body.get("ignoreCache")),
        "vfont": (body.get("vfont") or "").strip(),
        "output_mode": output_mode,
        "chunk_enabled": bool(body.get("chunkEnabled")),
        "chunk_size": int(body.get("chunkSize") or 50),
        "chunk_delay": int(body.get("chunkDelay") or 0),
        "scan_mode": bool(body.get("scanMode")),
        "translate_tables": bool(body.get("translateTables")),
        "translate_figures": bool(body.get("translateFigures")),
        "ocr_mode": bool(body.get("ocrMode")),
        "glossary": glossary,
        "auto_open": bool(body.get("autoOpen")),
    }
    return files, params


def test_connection(service: str, envs: dict) -> dict:
    cls_name = SERVICES.get(service, ("", ""))[0]
    tr_cls = get_translator_class(cls_name) if cls_name else None
    if not tr_cls:
        return {"ok": False, "msg": "无法加载这个翻译服务"}
    try:
        tr = tr_cls(lang_in="en", lang_out="zh", model="", envs=envs or {})
        out = tr.translate("hello")
        if out and str(out).strip():
            return {"ok": True, "msg": f'连接成功："hello" → "{str(out).strip()[:40]}"'}
        return {"ok": False, "msg": "服务返回了空结果，请检查配置"}
    except Exception as e:
        return {"ok": False, "msg": f"无法连接：{type(e).__name__}: {str(e)[:200]}"}


# ──────────────────────────────────────────────────────────────
#  HTTP 处理
# ──────────────────────────────────────────────────────────────
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003 - 关掉默认 stderr 日志
        pass

    # ── 基础响应 ──
    def _send(self, code: int, body: bytes, ctype: str, extra: dict = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _err(self, msg: str, code: int = 400):
        self._json({"ok": False, "error": str(msg)}, code)

    def _body_bytes(self) -> bytes:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0:
            return b""
        return self.rfile.read(n)

    def _body_json(self) -> dict:
        raw = self._body_bytes()
        if not raw:
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    # ── 路由 ──
    def do_GET(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        try:
            if path in ("/", "/index.html"):
                return self._static("index.html")
            if path.startswith("/static/"):
                return self._static(path[len("/static/"):])
            if path == "/api/ping":
                return self._json({"ok": True, "app": APP_NAME, "version": APP_VERSION})
            if path == "/api/meta":
                return self._json({
                    "app": {"name": APP_NAME, "title": APP_TITLE},
                    "services": {k: {"hint": v[1], "envs": [
                        {"name": e, "label": friendly_env(e), "placeholder": ph, "password": "KEY" in e.upper()}
                        for e, ph in SERVICE_ENVS.get(k, {}).items()]} for k, v in SERVICES.items()},
                    "langs": list(LANG_MAP.keys()),
                    "pageOptions": PAGE_OPTIONS,
                    "outputModes": list(OUTPUT_MODES.keys()),
                })
            if path == "/api/config":
                return self._json({"ok": True, "config": load_public_config()})
            if path == "/api/job":
                with STATE.lock:
                    job = json.loads(json.dumps(STATE.job))
                    pending = list(STATE.pending)
                    STATE.pending.clear()
                    files = [_public_file(m) for m in STATE.files.values()]
                return self._json({"ok": True, "job": job, "pending": pending, "files": files})
            if path.startswith("/api/file/") and path.endswith("/preview"):
                fid = path[len("/api/file/"):-len("/preview")]
                page = int((q.get("page") or ["0"])[0])
                width = int((q.get("width") or ["900"])[0])
                try:
                    data = _render_page_png(fid, page, width)
                except KeyError as e:
                    return self._err(e.args[0] if e.args else "文件不存在", 404)
                return self._send(200, data, "image/png")
            if path.startswith("/api/file/") and path.endswith("/thumb"):
                fid = path[len("/api/file/"):-len("/thumb")]
                page = int((q.get("page") or ["0"])[0])
                try:
                    data = _render_page_png(fid, page, 110)
                except KeyError as e:
                    return self._err(e.args[0] if e.args else "文件不存在", 404)
                return self._send(200, data, "image/png")
            if path.startswith("/api/download/"):
                token = path[len("/api/download/"):]
                with STATE.lock:
                    file_path = STATE.outputs.get(token)
                if not file_path or not os.path.isfile(file_path):
                    return self._err("文件不存在", 404)
                data = Path(file_path).read_bytes()
                name = os.path.basename(file_path)
                disp = f"attachment; filename*=UTF-8''{quote(name)}"
                return self._send(200, data, "application/pdf", {"Content-Disposition": disp})
            return self._err("not found", 404)
        except Exception as e:  # noqa: BLE001
            return self._err(f"{type(e).__name__}: {e}", 500)

    def do_POST(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)
        try:
            if path == "/api/upload":
                name = unquote((q.get("name") or ["document.pdf"])[0])
                data = self._body_bytes()
                if not data:
                    return self._err("没有收到文件内容")
                UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
                tmp = UPLOAD_DIR / f"_upload_{uuid.uuid4().hex}.pdf"
                tmp.write_bytes(data)
                try:
                    meta = _analyze_pdf(str(tmp), _norm_upload_name(name))
                except Exception as e:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
                    return self._err(str(e))
                final = UPLOAD_DIR / f"{meta['id']}.pdf"
                os.replace(tmp, final)
                meta["path"] = str(final.resolve())
                with STATE.lock:
                    STATE.files[meta["id"]] = meta
                return self._json({"ok": True, "file": _public_file(meta)})
            if path == "/api/files/clear":
                ids = self._body_json().get("ids")
                with STATE.lock:
                    if ids is None:
                        ids = list(STATE.files.keys())
                    removed = []
                    for fid in ids:
                        meta = STATE.files.pop(fid, None)
                        if meta:
                            removed.append(meta)
                    for key in list(STATE.page_cache.keys()):
                        if key[0] in ids:
                            STATE.page_cache.pop(key, None)
                for meta in removed:
                    if UPLOAD_DIR in Path(meta["path"]).parents:
                        try:
                            os.remove(meta["path"])
                        except OSError:
                            pass
                return self._json({"ok": True})
            if path == "/api/config":
                body = self._body_json()
                save_public_config(body)
                return self._json({"ok": True, "config": load_public_config()})
            if path == "/api/open-files":
                files = self._body_json().get("files") or []
                ids = ingest_paths([str(p) for p in files])
                return self._json({"ok": True, "ids": ids})
            if path == "/api/translate":
                body = self._body_json()
                try:
                    files, params = _build_translate_params(body)
                except ValueError as e:
                    return self._err(str(e))
                with STATE.lock:
                    if STATE.job.get("state") == "running":
                        return self._err("已有翻译任务在进行中")
                if body.get("saveConfig") is not False:
                    save_public_config(body.get("config") or {})
                _start_job(files, params)
                return self._json({"ok": True})
            if path == "/api/cancel":
                with STATE.lock:
                    STATE.cancel_flag = True
                return self._json({"ok": True})
            if path == "/api/test":
                body = self._body_json()
                res = test_connection(body.get("service") or "Bing", body.get("envs") or {})
                return self._json(res)
            if path.startswith("/api/open/"):
                token = path[len("/api/open/"):]
                with STATE.lock:
                    file_path = STATE.outputs.get(token)
                if not file_path or not os.path.isfile(file_path):
                    return self._err("文件不存在", 404)
                try:
                    _open_with_default_app(file_path)
                    return self._json({"ok": True})
                except Exception as e:
                    return self._err(str(e))
            if path == "/api/open-folder":
                OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
                try:
                    _open_with_default_app(str(OUTPUT_DIR.resolve()))
                    return self._json({"ok": True})
                except Exception as e:
                    return self._err(str(e))
            if path == "/api/quit":
                self._json({"ok": True})
                threading.Timer(0.3, lambda: os._exit(0)).start()
                return
            return self._err("not found", 404)
        except Exception as e:  # noqa: BLE001
            return self._err(f"{type(e).__name__}: {e}\n{traceback.format_exc()[-500:]}", 500)

    def _static(self, rel: str):
        rel = os.path.normpath(rel).replace("\\", "/")
        if rel.startswith("..") or os.path.isabs(rel):
            return self._err("not found", 404)
        target = WEB_DIR / rel
        if not target.is_file():
            return self._err("not found", 404)
        ctype = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        return self._send(200, target.read_bytes(), ctype)


def _probe_instance(port: int) -> bool:
    import http.client
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
        conn.request("GET", "/api/ping")
        resp = conn.getresponse()
        data = json.loads(resp.read().decode("utf-8"))
        conn.close()
        return bool(data.get("ok") and data.get("app") == APP_NAME)
    except Exception:
        return False


def find_running_instance(start=8765, end=8795):
    """返回已有实例的端口号，找不到返回 None。

    先用裸 socket 判断端口是否有人监听（未占用直接跳过，毫秒级），
    只对已监听的端口发 HTTP 探测，避免逐个端口走 HTTP 超时拖慢启动。
    """
    for port in range(start, end):
        if not _port_open(port):
            continue
        if _probe_instance(port):
            return port
    return None


class LocalHTTPServer(ThreadingHTTPServer):
    """只绑 127.0.0.1。Windows 上用独占绑定，端口已被占用时 bind 会失败（用于单实例判断）。"""
    daemon_threads = True
    allow_reuse_address = sys.platform != "win32"

    def server_bind(self):
        if sys.platform == "win32" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            try:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            except OSError:
                pass
        super().server_bind()


def make_server(port: int):
    return LocalHTTPServer(("127.0.0.1", port), Handler)


def notify_existing(port: int, files: list, open_browser: bool = True):
    """把 PDF 路径发给已经运行的实例，并打开浏览器标签指向它。"""
    import http.client
    url_path = "/api/open-files"
    if files:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("POST", url_path,
                         body=json.dumps({"files": files}).encode("utf-8"),
                         headers={"Content-Type": "application/json"})
            conn.getresponse().read()
            conn.close()
        except Exception:
            pass
    if open_browser:
        webbrowser.open(f"http://127.0.0.1:{port}/")
