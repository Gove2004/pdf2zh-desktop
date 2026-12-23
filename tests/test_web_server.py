# -*- coding: utf-8 -*-
"""本地网页服务（ui/server.py）的离线接口测试：不发起任何真实翻译请求。"""
import asyncio
import http.client
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import fitz

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="pdf2zh_web_tests_"))
os.environ["PDF2ZH_CONFIG_FILE"] = str(_TMP / "app.json")
os.environ["PDF2ZH_DATA_DIR"] = str(_TMP / "data")
os.environ["PDF2ZH_LOGS_DIR"] = str(_TMP / "logs")
os.environ["PDF2ZH_OUTPUT_DIR"] = str(_TMP / "out")
os.environ["PDF2ZH_CACHE_DIR"] = str(_TMP / "cache")
os.environ["PDF2ZH_CONFIG_DIR"] = str(_TMP / "corecfg")
os.environ["PDF2ZH_SKIP_ACL"] = "1"

import ui.config as ui_config  # noqa: E402
import ui.server as ui_server  # noqa: E402
from ui.server import make_server  # noqa: E402


def _pdf_bytes(pages: int = 2) -> bytes:
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Hello web server test page {i + 1}")
    data = doc.tobytes()
    doc.close()
    return data


class WebServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server(0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="case_", dir=str(_TMP)))
        ui_config.CONFIG_FILE = str(self.tmp / "cfg.json")
        ui_config._CACHE_DATA = None
        ui_config._CACHE_PATH = None
        os.environ["PDF2ZH_SKIP_ACL"] = "1"
        with ui_server.STATE.lock:
            old = ui_server.STATE.file
            ui_server.STATE.file = None
            ui_server.STATE.job = ui_server.STATE._idle_job()
            ui_server.STATE.outputs = {}
            ui_server.STATE.cancel_flag = False
            ui_server.STATE.page_cache.clear()
            ui_server.STATE.page_cache_bytes = 0
        ui_server._drop_file_meta(old)

    # ── HTTP 辅助 ──
    def _req(self, method: str, path: str, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=15)
        h = dict(headers or {})
        if isinstance(body, dict):
            body = json.dumps(body).encode("utf-8")
            h.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=body, headers=h)
        resp = conn.getresponse()
        data = resp.read()
        ctype = resp.getheader("Content-Type", "")
        conn.close()
        return resp.status, data, ctype

    def _json(self, method: str, path: str, body=None):
        status, data, _ = self._req(method, path, body)
        return status, json.loads(data.decode("utf-8"))

    def _upload(self, name="sample.pdf", pages=2):
        status, data, _ = self._req("POST", f"/api/upload?name={name}", body=_pdf_bytes(pages))
        return status, json.loads(data.decode("utf-8"))

    def _wait_job(self, timeout=5.0):
        deadline = time.time() + timeout
        job = None
        while time.time() < deadline:
            _, res = self._json("GET", "/api/job")
            job = res["job"]
            if job["state"] != "running":
                return job
            time.sleep(0.05)
        return job

    # ── 测试 ──
    def test_ping_meta_and_static(self):
        status, data = self._json("GET", "/api/ping")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["app"], "pdf2zh")

        status, meta = self._json("GET", "/api/meta")
        self.assertEqual(status, 200)
        self.assertEqual(set(meta["services"]), {"Bing", "Google", "AI"})
        self.assertNotIn("outputModes", meta)
        self.assertIn("pageOptions", meta)
        self.assertIn("简体中文", meta["langs"])

        status, html, ctype = self._req("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("text/html", ctype)
        self.assertIn("把单个 PDF 拖到这里", html.decode("utf-8"))
        status, js, _ = self._req("GET", "/static/app.js")
        self.assertEqual(status, 200)
        self.assertIn("uploadSingle", js.decode("utf-8"))

    def test_config_save_strips_output_mode(self):
        status, res = self._json("POST", "/api/config", {
            "service": "Google", "dark_mode": True, "output_mode": "both",
            "api": {"OPENAILIKED_BASE_URL": "https://example.test/v1",
                    "OPENAILIKED_API_KEY": "sk-web", "OPENAILIKED_MODEL": "m"},
        })
        self.assertEqual(status, 200)
        self.assertTrue(res["ok"])
        self.assertNotIn("output_mode", res["config"])
        self.assertEqual(res["config"]["service"], "Google")
        self.assertTrue(res["config"]["dark_mode"])
        self.assertEqual(res["config"]["api"]["OPENAILIKED_API_KEY"], "sk-web")
        raw = json.loads((self.tmp / "cfg.json").read_text(encoding="utf-8"))
        self.assertNotIn("output_mode", raw)
        self.assertNotIn("sk-web", (self.tmp / "cfg.json").read_text(encoding="utf-8"))

    def test_upload_replace_clear_and_preview(self):
        status, res = self._upload("first.pdf", pages=2)
        self.assertEqual(status, 200)
        first = res["file"]
        self.assertEqual(first["name"], "first.pdf")
        self.assertEqual(first["pages"], 2)
        self.assertEqual(len(first["sizes"]), 2)
        first_path = ui_server.STATE.file["path"]

        status, png, ctype = self._req("GET", f"/api/file/{first['id']}/preview?page=0&width=200")
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "image/png")
        self.assertTrue(png.startswith(b"\x89PNG"))
        status, _, _ = self._req("GET", f"/api/file/{first['id']}/preview?page=9")
        self.assertEqual(status, 404)

        status, res = self._upload("second.pdf", pages=1)
        self.assertEqual(status, 200)
        self.assertNotEqual(res["file"]["id"], first["id"])
        self.assertFalse(Path(first_path).exists(), "替换上传后旧临时文件应删除")

        _, job = self._json("GET", "/api/job")
        self.assertEqual(job["file"]["name"], "second.pdf")
        self.assertEqual(job["job"]["state"], "idle")

        status, res = self._json("POST", "/api/files/clear", {})
        self.assertTrue(res["ok"])
        _, job = self._json("GET", "/api/job")
        self.assertIsNone(job["file"])

    def test_upload_rejects_non_pdf(self):
        status, data, _ = self._req("POST", "/api/upload?name=x.pdf", body=b"not a pdf")
        self.assertEqual(status, 400)
        self.assertFalse(json.loads(data.decode("utf-8"))["ok"])

    def test_translate_validation_errors(self):
        status, res = self._json("POST", "/api/translate", {"service": "Bing"})
        self.assertEqual(status, 400)
        self.assertIn("拖到右侧", res["error"])

        self._upload("sample.pdf", pages=3)
        base = {"service": "Bing", "langFrom": "English", "langTo": "简体中文", "pageChoice": "全部页面"}

        status, res = self._json("POST", "/api/translate", dict(base, pageChoice="自定义", customPages=""))
        self.assertEqual(status, 400)
        self.assertIn("自定义页码", res["error"])

        status, res = self._json("POST", "/api/translate", dict(base, pageChoice="自定义", customPages="abc"))
        self.assertEqual(status, 400)
        self.assertTrue(res["error"])

        status, res = self._json("POST", "/api/translate", dict(base, pageChoice="自定义", customPages="9"))
        self.assertEqual(status, 400)

        status, res = self._json("POST", "/api/translate", dict(base, langTo="English"))
        self.assertEqual(status, 400)
        self.assertIn("相同", res["error"])

        status, res = self._json("POST", "/api/translate", dict(base, service="AI", envs={}))
        self.assertEqual(status, 400)
        self.assertIn("API 地址", res["error"])
        self.assertIn("API 密钥", res["error"])
        self.assertIn("模型", res["error"])

        status, res = self._json("POST", "/api/translate", dict(base, vfont="(["))
        self.assertEqual(status, 400)
        self.assertIn("正则", res["error"])

    def test_fake_translate_job_done_and_download(self):
        _, up = self._upload("sample.pdf", pages=3)
        fid = up["file"]["id"]
        seen = {}

        def fake_translate_one(params, emit, cancelled, net_state_cb=None):
            seen.update(params)
            emit(50, "翻译中")
            out_dir = Path(params["output_dir"])
            out_dir.mkdir(parents=True, exist_ok=True)
            out = out_dir / "sample-mono.pdf"
            doc = fitz.open()
            doc.new_page()
            doc.save(str(out))
            doc.close()
            return {"mono": str(out)}

        body = {
            "fileIds": [fid], "service": "Bing", "langFrom": "English", "langTo": "简体中文",
            "pageChoice": "自定义", "customPages": "1-2", "threads": 99,
            "chunkEnabled": True, "chunkSize": 999, "chunkDelay": -5,
            "prompt": "请翻译：$text", "glossary": "A=B", "vfont": "^CM",
            "saveConfig": True, "autoOpen": False,
        }
        with patch.object(ui_server, "translate_one", side_effect=fake_translate_one):
            status, res = self._json("POST", "/api/translate", body)
            self.assertEqual(status, 200)
            self.assertTrue(res["ok"])
            job = self._wait_job()
        self.assertEqual(job["state"], "done")
        self.assertEqual(seen["pages"], [0, 1])
        self.assertEqual(seen["threads"], 16)
        self.assertEqual(seen["chunk_size"], 200)
        self.assertEqual(seen["chunk_delay"], 0)
        self.assertEqual(seen["glossary"], {"A": "B"})
        self.assertEqual(seen["vfont"], "^CM")
        self.assertIsNotNone(seen["prompt"])
        self.assertTrue(seen["chunk_enabled"])

        mono = job["outputs"]["mono"]
        self.assertTrue(mono["name"].endswith("sample-mono.pdf"))
        status, data, ctype = self._req("GET", mono["url"])
        self.assertEqual(status, 200)
        self.assertEqual(ctype, "application/pdf")
        self.assertTrue(data.startswith(b"%PDF-"))
        _, _, _ = self._req("GET", mono["url"])

    def test_cancel_job(self):
        self._upload("sample.pdf", pages=1)
        started = threading.Event()

        def blocking_translate(params, emit, cancelled, net_state_cb=None):
            started.set()
            for _ in range(200):
                if cancelled():
                    raise asyncio.CancelledError
                time.sleep(0.02)
            raise RuntimeError("超时")

        body = {"service": "Bing", "langFrom": "English", "langTo": "简体中文",
                "pageChoice": "仅首页", "saveConfig": False, "autoOpen": False}
        with patch.object(ui_server, "translate_one", side_effect=blocking_translate):
            status, res = self._json("POST", "/api/translate", body)
            self.assertEqual(status, 200)
            self.assertTrue(started.wait(2))
            status, res = self._json("POST", "/api/cancel", {})
            self.assertTrue(res["ok"])
            job = self._wait_job()
        self.assertEqual(job["state"], "cancelled")


def tearDownModule():
    shutil.rmtree(_TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()