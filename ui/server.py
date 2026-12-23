# -*- coding: utf-8 -*-
"""本地 HTTP 服务 + 浏览器界面后端。

只监听 127.0.0.1:11224，由 ui/app.py 在前台启动后用系统默认浏览器打开。
职责：静态页面、配置读写、单个 PDF 上传与预览渲染、翻译任务调度
（后台线程跑 translate_worker.translate_one，只产出单语版）、输出文件打开/下载。
不依赖任何 GUI 框架。
"""
from __future__ import annotations

import asyncio
import json
import os
import re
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

import app_paths
from ui.config import UserConfigManager
from ui.glossary import parse_glossary_text
from ui.services import (
    LANG_MAP, PAGE_OPTIONS, SERVICE_ALIASES, SERVICE_ENVS, SERVICES,
    friendly_env, test_connection as run_connection_test,
)
from ui.translate_worker import (
    WORKER_STACK_SIZE, friendly_error, get_translator_class,
    parse_page_range, translate_one,
)
from ui.version import APP_NAME, APP_TITLE, APP_VERSION

WEB_DIR = Path(__file__).resolve().parent / "web"
DEFAULT_PORT = 11224
MAX_UPLOAD_BYTES = 500 * 1024 * 1024

DEFAULT_CONFIG = {
    "service": "Bing",
    "lang_from": "English",
    "lang_to": "简体中文",
    "page_range": "全部页面",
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


def _upload_dir() -> Path:
    d = Path(app_paths.output_dir()) / "uploads"
    d.mkdir(parents=True, exist_ok=True)
    return d


# ──────────────────────────────────────────────────────────────
#  全局状态（只支持单个 PDF）
# ──────────────────────────────────────────────────────────────
class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.file = None                   # 当前单个 PDF 的元信息
        self.outputs = {}                  # token -> 输出文件绝对路径
        self.job = self._idle_job()
        self.cancel_flag = False
        self.worker_thread = None
        self.page_cache = OrderedDict()    # (file_id, page, width) -> png bytes
        self.page_cache_bytes = 0

    @staticmethod
    def _idle_job():
        return {
            "id": 0, "state": "idle", "progress": 0, "desc": "",
            "error": "", "outputs": {},
        }


STATE = State()
PAGE_CACHE_LIMIT = 160 * 1024 * 1024
_ACTIVE_SERVER = None


def _public_file(meta: dict | None) -> dict | None:
    if not meta:
        return None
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
        if n < 1:
            raise ValueError("PDF 文件没有可翻译的页面")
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
            "pages": n, "sizes": sizes, "autos": autos}


def _drop_file_meta(meta: dict | None):
    """删除上传目录里的临时文件（仅限 uploads 下）。"""
    if not meta:
        return
    try:
        path = Path(meta["path"]).resolve()
        up = _upload_dir().resolve()
        if up in path.parents:
            path.unlink(missing_ok=True)
    except OSError:
        pass


def _set_single_file(meta: dict):
    with STATE.lock:
        old = STATE.file
        STATE.file = meta
        STATE.page_cache.clear()
        STATE.page_cache_bytes = 0
    if old and old.get("id") != meta.get("id"):
        _drop_file_meta(old)


def register_upload_file(tmp_path: Path, name: str) -> dict:
    """把已落盘的临时 PDF 移到上传目录并登记为当前唯一文件。"""
    meta = _analyze_pdf(str(tmp_path), _norm_upload_name(name))
    final = _upload_dir() / f"{meta['id']}.pdf"
    os.replace(str(tmp_path), str(final))
    meta["path"] = str(final.resolve())
    _set_single_file(meta)
    return meta


def ingest_paths(paths: list) -> list:
    """命令行传入的本地 PDF：只取第一个，复制进上传目录并登记。"""
    for p in paths:
        if not p.lower().endswith(".pdf") or not os.path.isfile(p):
            continue
        up = _upload_dir()
        tmp = up / f"_ingest_{uuid.uuid4().hex}.pdf"
        try:
            with open(p, "rb") as fi, open(tmp, "wb") as fo:
                while True:
                    buf = fi.read(1024 * 1024)
                    if not buf:
                        break
                    fo.write(buf)
            meta = register_upload_file(tmp, os.path.basename(p))
            return [meta["id"]]
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
    return []


def _render_page_png(file_id: str, page: int, width: int) -> bytes:
    key = (file_id, page, width)
    with STATE.lock:
        data = STATE.page_cache.get(key)
        if data is not None:
            STATE.page_cache.move_to_end(key)
            return data
        meta = STATE.file
    if not meta or meta["id"] != file_id:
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
    api = {}
    for env_name in SERVICE_ENVS["AI"]:
        api[env_name] = UserConfigManager.get_api_value(env_name, "")
    cfg["api"] = api
    cfg.pop("api_configs", None)
    cfg.pop("output_mode", None)
    return cfg


def save_public_config(data: dict) -> dict:
    """把前端发来的设置合并写回配置文件（未出现的键保持原值）。"""
    if not isinstance(data, dict):
        return {"ok": False, "error": "配置格式不对"}
    def _mutate(saved: dict):
        api_configs = dict(saved.get("api_configs") or {})
        if isinstance(data.get("api"), dict):
            for env_name in SERVICE_ENVS["AI"]:
                if env_name in data["api"]:
                    value = str(data["api"][env_name] or "").strip()
                    if value:
                        api_configs[env_name] = UserConfigManager.encode_sensitive(value)
                    else:
                        api_configs.pop(env_name, None)
        scalar_keys = (
            "service", "lang_from", "lang_to", "page_range", "threads",
            "skip_subset_fonts", "ignore_cache", "auto_glossary", "auto_open",
            "chunk_enabled", "chunk_size", "chunk_delay", "scan_mode", "ocr_mode",
            "translate_tables", "translate_figures", "vfont", "prompt", "glossary",
            "dark_mode",
        )
        for k in scalar_keys:
            if k in data:
                saved[k] = data[k]
        saved.pop("output_mode", None)
        saved["api_configs"] = api_configs
        return saved
    UserConfigManager.update_config(_mutate)
    return {"ok": True, "config": load_public_config()}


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


def _start_job(meta: dict, params: dict):
    name = meta["name"]

    def run():
        net_state = None

        def set_net_state(st):
            nonlocal net_state
            net_state = st

        with STATE.lock:
            STATE.job = {
                "id": int(time.time() * 1000), "state": "running",
                "progress": 0, "desc": "正在准备…", "error": "", "outputs": {},
            }

        def emit(pct, desc):
            with STATE.lock:
                STATE.job["progress"] = max(0, min(100, int(pct)))
                if desc:
                    STATE.job["desc"] = desc

        p = dict(params)
        p["file_path"] = meta["path"]
        auto_open = bool(p.pop("auto_open", False))
        try:
            result = translate_one(
                p, emit, lambda: STATE.cancel_flag, net_state_cb=set_net_state,
            )
            path = (result or {}).get("mono")
            if not path or not os.path.exists(path):
                raise RuntimeError("翻译完成但未生成输出文件")
            entry = _output_entry(path)
            with STATE.lock:
                STATE.job["outputs"] = {"mono": entry}
                STATE.job["state"] = "done"
                STATE.job["progress"] = 100
                STATE.job["desc"] = "翻译完成"
            if auto_open:
                try:
                    _open_with_default_app(path)
                except Exception:
                    pass
        except BaseException as e:  # noqa: BLE001
            if isinstance(e, SystemExit):
                e = RuntimeError("模型加载进程异常退出")
            if STATE.cancel_flag and isinstance(e, (asyncio.CancelledError, KeyboardInterrupt)):
                with STATE.lock:
                    STATE.job["state"] = "cancelled"
                    STATE.job["desc"] = "已取消"
                return
            msg = friendly_error(e, net_state)
            with STATE.lock:
                STATE.job["state"] = "error"
                STATE.job["error"] = msg
                STATE.job["desc"] = "翻译失败"

    with STATE.lock:
        STATE.cancel_flag = False
        STATE.job = {
            "id": int(time.time() * 1000), "state": "running",
            "progress": 0, "desc": "正在准备…", "error": "", "outputs": {},
        }
    try:
        threading.stack_size(WORKER_STACK_SIZE)
    except (ValueError, RuntimeError):
        pass
    t = threading.Thread(target=run, name="translate-worker", daemon=True)
    STATE.worker_thread = t
    t.start()


def _validate_vfont(vfont: str) -> str:
    vfont = (vfont or "").strip()
    if not vfont:
        return ""
    if len(vfont) > 200:
        raise ValueError("公式字体正则过长（最多 200 字符）")
    try:
        re.compile(vfont)
    except re.error as e:
        raise ValueError(f"公式字体正则不合法：{e}")
    return vfont


def _build_translate_params(body: dict) -> tuple:
    """校验前端参数，返回 (file_meta, params)；出错抛 ValueError。"""
    with STATE.lock:
        meta = STATE.file
    if not meta or not os.path.isfile(meta.get("path", "")):
        raise ValueError("请先将单个 PDF 拖到右侧预览区")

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
    envs = {k: str(v).strip() for k, v in (body.get("envs") or {}).items() if str(v).strip()}
    for env_name in SERVICE_ENVS.get(service, {}):
        if not envs.get(env_name):
            problems.append(f"{friendly_env(env_name)}未填写")
    try:
        doc = fitz.open(meta["path"])
        try:
            if doc.is_encrypted:
                problems.append(f"{meta['name']} 已加密，无法翻译")
            if doc.page_count < 1:
                problems.append(f"{meta['name']} 没有可翻译的页面")
        finally:
            doc.close()
    except Exception:
        problems.append(f"{meta['name']} 可能已损坏")
    if problems:
        raise ValueError("发现以下问题：\n" + "\n".join(f"· {p}" for p in problems))

    page_choice = body.get("pageChoice") or "全部页面"
    if page_choice not in PAGE_OPTIONS:
        raise ValueError("页面范围选项不对")
    page_count = int(meta.get("pages") or 0)
    if page_choice == "仅首页":
        pages = [0]
    elif page_choice == "前5页":
        pages = list(range(min(5, page_count)))
    elif page_choice == "自定义":
        text = (body.get("customPages") or "").strip()
        if not text:
            raise ValueError("请填写自定义页码范围，例如 1-5, 8")
        try:
            pages = parse_page_range(text, page_count=page_count)
        except ValueError as e:
            raise ValueError(str(e))
    else:
        pages = None

    try:
        threads = int(body.get("threads") or 4)
        chunk_size = int(body.get("chunkSize") or 50)
        chunk_delay = int(body.get("chunkDelay") or 0)
    except (TypeError, ValueError):
        raise ValueError("线程数或分块参数不是数字")
    threads = max(1, min(16, threads))
    chunk_size = max(5, min(200, chunk_size))
    chunk_delay = max(0, min(120, chunk_delay))

    vfont = _validate_vfont(body.get("vfont") or "")
    prompt_text = (body.get("prompt") or "").strip()
    prompt_tpl = None
    if prompt_text:
        try:
            prompt_tpl = Template(prompt_text)
            prompt_tpl.substitute(lang_in="en", lang_out="zh", text="x")
        except Exception as e:
            raise ValueError(f"提示词模板格式不正确：{e}")

    glossary = parse_glossary_text(body.get("glossary") or "")

    params = {
        "translator": tr_cls,
        "lang_from": lang_from,
        "lang_to": lang_to,
        "pages": pages,
        "threads": threads,
        "envs": envs,
        "prompt": prompt_tpl,
        "skip_subset_fonts": bool(body.get("skipFonts")),
        "auto_glossary": bool(body.get("autoGlossary")),
        "ignore_cache": bool(body.get("ignoreCache")),
        "vfont": vfont,
        "chunk_enabled": bool(body.get("chunkEnabled")),
        "chunk_size": chunk_size,
        "chunk_delay": chunk_delay,
        "scan_mode": bool(body.get("scanMode")),
        "translate_tables": bool(body.get("translateTables")),
        "translate_figures": bool(body.get("translateFigures")),
        "ocr_mode": bool(body.get("ocrMode")),
        "glossary": glossary,
        "auto_open": bool(body.get("autoOpen")),
        "output_dir": str(app_paths.output_dir()),
    }
    return meta, params


def test_connection(service: str, envs: dict) -> dict:
    cls_name = SERVICES.get(service, ("", ""))[0]
    tr_cls = get_translator_class(cls_name) if cls_name else None
    if not tr_cls:
        return {"ok": False, "msg": "无法加载这个翻译服务"}
    ok, msg = run_connection_test(tr_cls, envs or {})
    return {"ok": ok, "msg": msg}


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
        if n > MAX_UPLOAD_BYTES:
            raise ValueError("上传文件过大（上限 500 MB）")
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
                })
            if path == "/api/config":
                return self._json({"ok": True, "config": load_public_config()})
            if path == "/api/job":
                with STATE.lock:
                    job = json.loads(json.dumps(STATE.job))
                    meta = _public_file(STATE.file)
                return self._json({"ok": True, "job": job, "file": meta})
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
                with STATE.lock:
                    if STATE.job.get("state") == "running":
                        return self._err("正在翻译，请先取消或等待完成")
                name = unquote((q.get("name") or ["document.pdf"])[0])
                data = self._body_bytes()
                if not data:
                    return self._err("没有收到文件内容")
                if not data.lstrip()[:5].startswith(b"%PDF-"):
                    return self._err("只能拖入 PDF 文件")
                up = _upload_dir()
                tmp = up / f"_upload_{uuid.uuid4().hex}.pdf"
                tmp.write_bytes(data)
                try:
                    meta = register_upload_file(tmp, name)
                except Exception as e:
                    try:
                        tmp.unlink(missing_ok=True)
                    except OSError:
                        pass
                    return self._err(str(e))
                return self._json({"ok": True, "file": _public_file(meta)})
            if path == "/api/files/clear":
                with STATE.lock:
                    old = STATE.file
                    STATE.file = None
                    STATE.page_cache.clear()
                    STATE.page_cache_bytes = 0
                _drop_file_meta(old)
                return self._json({"ok": True})
            if path == "/api/config":
                return self._json(save_public_config(self._body_json()))
            if path == "/api/open-files":
                files = self._body_json().get("files") or []
                ids = ingest_paths([str(p) for p in files[:1]])
                return self._json({"ok": True, "ids": ids})
            if path == "/api/translate":
                body = self._body_json()
                with STATE.lock:
                    if STATE.job.get("state") == "running":
                        return self._err("已有翻译任务在进行中")
                try:
                    meta, params = _build_translate_params(body)
                except ValueError as e:
                    return self._err(str(e))
                if body.get("saveConfig") is not False:
                    save_public_config(body.get("config") or {})
                _start_job(meta, params)
                return self._json({"ok": True})
            if path == "/api/clear-cache":
                with STATE.lock:
                    if STATE.job.get("state") == "running":
                        return self._err("正在翻译中，请等结束后再清空缓存")
                try:
                    from pdf2zh.cache import clear_cache
                    clear_cache()
                    return self._json({"ok": True})
                except Exception as e:
                    return self._err(str(e))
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
                folder = app_paths.output_dir()
                try:
                    _open_with_default_app(str(folder.resolve()))
                    return self._json({"ok": True})
                except Exception as e:
                    return self._err(str(e))
            if path == "/api/quit":
                self._json({"ok": True})
                srv = _ACTIVE_SERVER
                if srv is not None:
                    threading.Thread(target=srv.shutdown, daemon=True).start()
                else:
                    threading.Timer(0.3, lambda: os._exit(0)).start()
                return
            return self._err("not found", 404)
        except Exception as e:  # noqa: BLE001
            return self._err(f"{type(e).__name__}: {e}", 400)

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


def make_server(port: int = DEFAULT_PORT):
    global _ACTIVE_SERVER
    srv = LocalHTTPServer(("127.0.0.1", port), Handler)
    _ACTIVE_SERVER = srv
    return srv


def notify_existing(port: int, files: list, open_browser: bool = True):
    """把 PDF 路径发给已经运行的实例，并打开浏览器标签指向它。"""
    import http.client
    if files:
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("POST", "/api/open-files",
                         body=json.dumps({"files": files[:1]}).encode("utf-8"),
                         headers={"Content-Type": "application/json"})
            conn.getresponse().read()
            conn.close()
        except Exception:
            pass
    if open_browser:
        webbrowser.open(f"http://127.0.0.1:{port}/")