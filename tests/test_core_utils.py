# -*- coding: utf-8 -*-
"""纯函数、配置、缓存与翻译器缓存键的单元测试（仅标准库 unittest，离线运行）。"""
import asyncio
import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from string import Template
from types import SimpleNamespace
from unittest.mock import patch

import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="pdf2zh_tests_"))
os.environ["PDF2ZH_CONFIG_FILE"] = str(_TMP / "app.json")
os.environ["PDF2ZH_DATA_DIR"] = str(_TMP / "data")
os.environ["PDF2ZH_CACHE_DIR"] = str(_TMP / "cache")
os.environ["PDF2ZH_CONFIG_DIR"] = str(_TMP / "corecfg")
os.environ["PDF2ZH_SKIP_ACL"] = "1"

import app_paths  # noqa: E402
import ui.config as ui_config  # noqa: E402
from ui.config import UserConfigManager  # noqa: E402
from ui.glossary import normalize_glossary_import, parse_glossary_text  # noqa: E402
from ui.translate_worker import parse_page_range  # noqa: E402


class PageRangeTests(unittest.TestCase):
    def test_valid_ranges(self):
        self.assertEqual(parse_page_range("1-3, 5"), [0, 1, 2, 4])
        self.assertEqual(parse_page_range("2"), [1])
        self.assertEqual(parse_page_range("1,1,2-3"), [0, 1, 2])
        self.assertEqual(parse_page_range("  "), [])
        self.assertEqual(parse_page_range("1-2", page_count=3), [0, 1])

    def test_invalid_ranges_raise(self):
        for text in ("abc", "0", "5-3", "1-", "-2", "1,,x"):
            with self.assertRaises(ValueError, msg=text):
                parse_page_range(text)
        with self.assertRaises(ValueError):
            parse_page_range("4", page_count=3)
        with self.assertRaises(ValueError):
            parse_page_range("1-99999999")


class GlossaryTests(unittest.TestCase):
    def test_parse(self):
        text = "# 注释\n\nTransformer=变换器\n bad line\nA = B \nTransformer=转换器\n"
        self.assertEqual(parse_glossary_text(text), {"Transformer": "转换器", "A": "B"})

    def test_normalize(self):
        raw = "a,b\nc\td\n#x=1\ne=f,g\n"
        normalized = normalize_glossary_import(raw)
        self.assertEqual(normalized.splitlines(), ["a=b", "c=d", "e=f,g"])
        self.assertEqual(parse_glossary_text(normalized)["a"], "b")


class AppPathsTests(unittest.TestCase):
    def test_env_overrides(self):
        env = {
            "PDF2ZH_DATA_DIR": str(_TMP / "data2"),
            "PDF2ZH_OUTPUT_DIR": str(_TMP / "out2"),
            "PDF2ZH_LOGS_DIR": str(_TMP / "logs2"),
            "PDF2ZH_CONFIG_FILE": str(_TMP / "cfg2.json"),
        }
        with patch.dict(os.environ, env, clear=False):
            self.assertEqual(app_paths.writable_root(), Path(env["PDF2ZH_DATA_DIR"]).resolve())
            self.assertEqual(app_paths.output_dir(), Path(env["PDF2ZH_OUTPUT_DIR"]).resolve())
            self.assertEqual(app_paths.logs_dir(), Path(env["PDF2ZH_LOGS_DIR"]).resolve())
            self.assertEqual(app_paths.config_file(), Path(env["PDF2ZH_CONFIG_FILE"]).resolve())
            self.assertTrue(app_paths.output_dir().is_dir())


class UIConfigTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="pdf2zh_cfg_", dir=str(_TMP)))
        self.cfg = self.dir / "app.json"
        ui_config.CONFIG_FILE = str(self.cfg)
        ui_config._CACHE_DATA = None
        ui_config._CACHE_PATH = None
        os.environ["PDF2ZH_SKIP_ACL"] = "1"

    def test_sensitive_roundtrip_and_legacy(self):
        encrypted = UserConfigManager.encode_sensitive("sk-测试-密钥")
        self.assertTrue(encrypted.startswith(("dpapi:", "b64:")))
        if sys.platform == "win32":
            self.assertTrue(encrypted.startswith("dpapi:"))
            self.assertTrue(UserConfigManager.is_encrypted(encrypted))
        self.assertNotIn("sk-测试", encrypted)
        self.assertEqual(UserConfigManager.decode_sensitive(encrypted), "sk-测试-密钥")
        legacy = "b64:" + base64.b64encode("sk-legacy".encode("utf-8")).decode("utf-8")
        self.assertEqual(UserConfigManager.decode_sensitive(legacy), "sk-legacy")
        self.assertEqual(UserConfigManager.decode_sensitive("dpapi:not-base64"), "")
        self.assertEqual(UserConfigManager.decode_sensitive(""), "")

    def test_atomic_save_backup_and_recovery(self):
        ok = UserConfigManager.update_config(
            lambda c: c.update({"service": "AI", "nested": {"k": 1}})
        )
        self.assertTrue(ok)
        self.assertTrue(self.cfg.exists())
        self.assertFalse(self.cfg.with_name(self.cfg.name + ".bak").exists())
        raw = json.loads(self.cfg.read_text(encoding="utf-8"))
        self.assertEqual(raw["service"], "AI")

        self.assertTrue(UserConfigManager.update_config(lambda c: c.__setitem__("threads", 2)))
        bak = self.cfg.with_name(self.cfg.name + ".bak")
        self.assertTrue(bak.exists())
        self.assertEqual(json.loads(bak.read_text(encoding="utf-8"))["service"], "AI")

        # 写坏主文件：加载时应改名为 .broken.json 并从 .bak 恢复
        self.cfg.write_text("{broken", encoding="utf-8")
        ui_config._CACHE_DATA = None
        recovered = UserConfigManager.load_config(force=True)
        self.assertEqual(recovered.get("service"), "AI")
        self.assertTrue(self.cfg.with_name(self.cfg.stem + ".broken.json").exists())

    def test_get_api_value(self):
        UserConfigManager.save_config({
            "api_configs": {"OPENAILIKED_API_KEY": UserConfigManager.encode_sensitive("sk-abc")}
        })
        self.assertEqual(UserConfigManager.get_api_value("OPENAILIKED_API_KEY"), "sk-abc")
        self.assertEqual(UserConfigManager.get_api_value("MISSING", "d"), "d")


class CacheAndTranslatorTests(unittest.TestCase):
    def test_cache_empty_not_stored_and_clear(self):
        from pdf2zh.cache import TranslationCache, clear_cache
        cache = TranslationCache("test", {"p": 1})
        cache.set("hello", "你好")
        self.assertEqual(cache.get("hello"), "你好")
        cache.set("empty", "   ")
        cache.set("none", "")
        self.assertIsNone(cache.get("empty"))
        self.assertIsNone(cache.get("none"))
        self.assertTrue(clear_cache())
        self.assertIsNone(cache.get("hello"))

    def test_openai_prompt_changes_cache_key_and_secret_not_persisted(self):
        from pdf2zh.translator import OpenAIlikedTranslator
        envs = {
            "OPENAILIKED_BASE_URL": "http://127.0.0.1:9/v1",
            "OPENAILIKED_API_KEY": "sk-unit-secret",
            "OPENAILIKED_MODEL": "unit-model",
        }
        a = OpenAIlikedTranslator("en", "zh", "unit-model", envs=envs,
                                  prompt=Template("A $text"))
        b = OpenAIlikedTranslator("en", "zh", "unit-model", envs=envs,
                                  prompt=Template("B $text"))
        self.assertNotEqual(a.cache.translate_engine_params, b.cache.translate_engine_params)
        self.assertNotIn("sk-unit-secret", a.cache.translate_engine_params)
        core_cfg = _TMP / "corecfg" / "config.json"
        if core_cfg.exists():
            self.assertNotIn("sk-unit-secret", core_cfg.read_text(encoding="utf-8"))


class NetPolicyTests(unittest.TestCase):
    def test_classify(self):
        from pdf2zh import net_policy
        resp = requests.Response()
        resp.status_code = 401
        err = requests.HTTPError(response=resp)
        kind, msg = net_policy.classify(err)
        self.assertEqual(kind, "permanent")
        self.assertTrue(msg)
        resp2 = requests.Response()
        resp2.status_code = 429
        kind2, _ = net_policy.classify(requests.HTTPError(response=resp2))
        self.assertEqual(kind2, "transient")
        resp3 = requests.Response()
        resp3.status_code = 503
        self.assertEqual(net_policy.classify(requests.HTTPError(response=resp3))[0], "transient")
        self.assertEqual(net_policy.classify(TimeoutError("timed out"))[0], "transient")
        self.assertEqual(net_policy.classify(ConnectionError("refused"))[0], "transient")

    def test_sleep_cancelable(self):
        from pdf2zh import net_policy
        ev = asyncio.Event()
        ev.set()
        st = net_policy.reset(cancellation_event=ev, cancel_check=lambda: True)
        # 已取消时立即抛出 CancelledError（不会真正等待）
        with self.assertRaises(asyncio.CancelledError):
            net_policy._sleep_cancelable(st, 5)


def tearDownModule():
    try:
        shutil.rmtree(_TMP, ignore_errors=True)
    except Exception:
        pass


if __name__ == "__main__":
    unittest.main()