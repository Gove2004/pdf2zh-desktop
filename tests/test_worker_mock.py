# -*- coding: utf-8 -*-
"""翻译 worker 与 translate_one 的 mock 测试（不发起任何真实网络请求）。"""
import asyncio
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from string import Template
from types import SimpleNamespace
from unittest.mock import patch

import fitz

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="pdf2zh_worker_tests_"))
os.environ["PDF2ZH_CONFIG_FILE"] = str(_TMP / "app.json")
os.environ["PDF2ZH_DATA_DIR"] = str(_TMP / "data")
os.environ["PDF2ZH_CACHE_DIR"] = str(_TMP / "cache")
os.environ["PDF2ZH_CONFIG_DIR"] = str(_TMP / "corecfg")
os.environ["PDF2ZH_SKIP_ACL"] = "1"

import ui.translate_worker as tw  # noqa: E402
from ui.translate_worker import friendly_error, translate_one  # noqa: E402
from ui.services import test_connection  # noqa: E402


class FakeTranslator:
    name = "fake"
    envs = {}

    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


def _make_pdf(path: Path, pages: int = 1, encrypted: bool = False):
    doc = fitz.open()
    for i in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Hello worker test page {i + 1}")
    if encrypted:
        doc.save(str(path), encryption=fitz.PDF_ENCRYPT_AES_256,
                 owner_pw="owner-pw", user_pw="user-pw")
    else:
        doc.save(str(path))
    doc.close()


def _fake_state(**kw):
    base = dict(
        aborted=False, abort_reason="", mostly_failed=False,
        network_failure_message="大部分段落翻译失败", failed_count=0,
        warnings=[],
    )
    base.update(kw)
    return SimpleNamespace(**base)


class TranslateOneTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="case_", dir=str(_TMP)))
        self.src = self.dir / "sample.pdf"
        _make_pdf(self.src)
        self.out = self.dir / "out"
        self.out.mkdir()

    def _params(self, **kw):
        p = {
            "translator": FakeTranslator,
            "file_path": str(self.src),
            "lang_from": "en",
            "lang_to": "zh",
            "pages": None,
            "threads": 2,
            "envs": {},
            "output_dir": str(self.out),
            "chunk_enabled": False,
            "chunk_size": 50,
            "chunk_delay": 10,
            "prompt": None,
            "glossary": {},
        }
        p.update(kw)
        return p

    def test_encrypted_pdf_rejected_before_model_load(self):
        enc = self.dir / "enc.pdf"
        _make_pdf(enc, encrypted=True)
        with patch("pdf2zh.net_policy.install", return_value=_fake_state()), \
             patch.object(tw, "_load_model") as load_model:
            with self.assertRaises(RuntimeError) as ctx:
                translate_one(self._params(file_path=str(enc)), lambda *a: None, lambda: False)
            self.assertIn("已加密", str(ctx.exception))
            load_model.assert_not_called()

    def test_net_policy_install_failure_is_fatal(self):
        with patch("pdf2zh.net_policy.install", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError) as ctx:
                translate_one(self._params(), lambda *a: None, lambda: False)
            self.assertIn("网络策略初始化失败", str(ctx.exception))

    def test_normal_single_flow_and_chunk_params(self):
        state = _fake_state()
        calls = {}

        def fake_translate(**kwargs):
            calls.update(kwargs)
            out_dir = Path(kwargs["output"])
            doc = fitz.open()
            doc.new_page()
            doc.save(str(out_dir / "sample-mono.pdf"))
            doc.save(str(out_dir / "sample-dual.pdf"))
            doc.close()
            return [("mono", "dual")]

        prompt = Template("translate $text")
        with patch("pdf2zh.net_policy.install", return_value=state), \
             patch.object(tw, "_load_model", return_value=object()), \
             patch("pdf2zh.output_util.ensure_resaveable_pdf", return_value=False), \
             patch("pdf2zh.high_level.translate", side_effect=fake_translate), \
             patch("pdf2zh.toc_fix.fix_toc_pages", return_value=0):
            result = translate_one(
                self._params(
                    pages=[0], chunk_enabled=True, chunk_size=7, chunk_delay=3,
                    prompt=prompt, glossary={"a": "b"},
                ),
                lambda *a: None, lambda: False,
            )
        self.assertTrue(result["mono"].endswith("sample-mono.pdf"))
        self.assertTrue(Path(result["mono"]).exists())
        self.assertFalse((self.out / "sample-dual.pdf").exists(), "dual 产物应被清理")
        self.assertEqual(calls["chunk_size"], 7)
        self.assertEqual(calls["chunk_delay"], 3)
        self.assertEqual(calls["pages"], [0])
        self.assertIs(calls["prompt"], prompt)
        self.assertEqual(calls["glossary"], {"a": "b"})

    def test_mostly_failed_never_returns_success(self):
        state = _fake_state(mostly_failed=True, failed_count=9)

        def fake_translate(**kwargs):
            out_dir = Path(kwargs["output"])
            doc = fitz.open()
            doc.new_page()
            doc.save(str(out_dir / "sample-mono.pdf"))
            doc.close()

        with patch("pdf2zh.net_policy.install", return_value=state), \
             patch.object(tw, "_load_model", return_value=object()), \
             patch("pdf2zh.output_util.ensure_resaveable_pdf", return_value=False), \
             patch("pdf2zh.high_level.translate", side_effect=fake_translate):
            with self.assertRaises(RuntimeError) as ctx:
                translate_one(self._params(), lambda *a: None, lambda: False)
            self.assertIn("大部分段落翻译失败", str(ctx.exception))

    def test_aborted_never_returns_success(self):
        state = _fake_state(aborted=True, abort_reason="401 未授权")

        def fake_translate(**kwargs):
            out_dir = Path(kwargs["output"])
            doc = fitz.open()
            doc.new_page()
            doc.save(str(out_dir / "sample-mono.pdf"))
            doc.close()

        with patch("pdf2zh.net_policy.install", return_value=state), \
             patch.object(tw, "_load_model", return_value=object()), \
             patch("pdf2zh.output_util.ensure_resaveable_pdf", return_value=False), \
             patch("pdf2zh.high_level.translate", side_effect=fake_translate):
            with self.assertRaises(RuntimeError) as ctx:
                translate_one(self._params(), lambda *a: None, lambda: False)
            self.assertIn("401", str(ctx.exception))

    def test_ocr_branch_checks_mostly_failed(self):
        state = _fake_state(mostly_failed=True)

        class DummyScan:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def translate(self):
                out_dir = Path(self.kwargs["output_dir"])
                doc = fitz.open()
                doc.new_page()
                mono = out_dir / "sample-mono.pdf"
                doc.save(str(mono))
                doc.close()
                return str(mono), ""

        with patch("pdf2zh.net_policy.install", return_value=state), \
             patch.object(tw, "_load_model", return_value=object()), \
             patch("pdf2zh.output_util.ensure_resaveable_pdf", return_value=False), \
             patch("pdf2zh.ocr_pipeline.ScannedPdfTranslator", DummyScan):
            with self.assertRaises(RuntimeError) as ctx:
                translate_one(self._params(ocr_mode=True), lambda *a: None, lambda: False)
            self.assertIn("大部分段落翻译失败", str(ctx.exception))


class FriendlyErrorTests(unittest.TestCase):
    def test_runtime_error_passthrough(self):
        self.assertEqual(friendly_error(RuntimeError("可读错误")), "可读错误")
        self.assertEqual(friendly_error(ValueError("x")), "ValueError: x")

    def test_cancel_and_net_abort(self):
        self.assertEqual(friendly_error(asyncio.CancelledError()), "已取消")
        ns = _fake_state(aborted=True, abort_reason="403 禁止访问")
        self.assertEqual(friendly_error(asyncio.CancelledError(), ns), "403 禁止访问")
        self.assertEqual(friendly_error(RuntimeError("x"), ns), "403 禁止访问")

    def test_layout_model_error_passthrough(self):
        err = tw.LayoutModelError("模型坏了")
        self.assertEqual(friendly_error(err), "模型坏了")


class ConnectionTest(unittest.TestCase):
    def _envs(self):
        return {"OPENAILIKED_BASE_URL": "http://127.0.0.1:9/v1",
                "OPENAILIKED_API_KEY": "sk-test", "OPENAILIKED_MODEL": "m"}

    def test_ok(self):
        class OKTranslator:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def do_translate(self, text):
                assert text == "hello"
                return "你好"

        with patch("pdf2zh.net_policy._patch_openai"), patch("pdf2zh.net_policy._patch_requests"):
            ok, msg = test_connection(OKTranslator, self._envs())
        self.assertTrue(ok)
        self.assertIn("你好", msg)

    def test_failure(self):
        class BadTranslator:
            def __init__(self, **kwargs):
                pass

            def do_translate(self, text):
                raise RuntimeError("连接被拒绝")

        with patch("pdf2zh.net_policy._patch_openai"), patch("pdf2zh.net_policy._patch_requests"):
            ok, msg = test_connection(BadTranslator, self._envs())
        self.assertFalse(ok)
        self.assertTrue(msg)


def tearDownModule():
    try:
        shutil.rmtree(_TMP, ignore_errors=True)
    except Exception:
        pass


if __name__ == "__main__":
    unittest.main()