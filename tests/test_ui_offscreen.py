# -*- coding: utf-8 -*-
"""离屏 Qt 冒烟测试：主窗口、服务面板、校验、状态机与异步预览。"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ["QT_QPA_PLATFORM"] = "offscreen"

import fitz
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QApplication, QMessageBox, QShortcut

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="pdf2zh_ui_tests_"))
os.environ["PDF2ZH_CONFIG_FILE"] = str(_TMP / "app.json")
os.environ["PDF2ZH_DATA_DIR"] = str(_TMP / "data")
os.environ["PDF2ZH_LOGS_DIR"] = str(_TMP / "logs")
os.environ["PDF2ZH_OUTPUT_DIR"] = str(_TMP / "out")
os.environ["PDF2ZH_CACHE_DIR"] = str(_TMP / "cache")
os.environ["PDF2ZH_CONFIG_DIR"] = str(_TMP / "corecfg")
os.environ["PDF2ZH_SKIP_ACL"] = "1"

import ui.config as ui_config  # noqa: E402
from ui.config import UserConfigManager  # noqa: E402
from ui.pages.preview import _PageCache  # noqa: E402
from ui.pages.translate_page import _PageState  # noqa: E402
from ui.services import SERVICES, SERVICE_ENVS  # noqa: E402
from ui.main_window import MainWindow  # noqa: E402


def _make_pdf(path: Path, pages: int = 3):
    doc = fitz.open()
    for i in range(pages):
        p = doc.new_page(width=595, height=842)
        p.insert_text((72, 100), f"Hello UI test page {i + 1}")
    doc.save(str(path))
    doc.close()


def _wait(app, cond, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


class OffscreenUITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="case_", dir=str(_TMP)))
        self.cfg = self.dir / "app.json"
        ui_config.CONFIG_FILE = str(self.cfg)
        ui_config._CACHE_DATA = None
        ui_config._CACHE_PATH = None
        os.environ["PDF2ZH_SKIP_ACL"] = "1"
        os.environ["PDF2ZH_OUTPUT_DIR"] = str(self.dir / "out")
        os.environ["PDF2ZH_DATA_DIR"] = str(self.dir / "data")
        os.environ["PDF2ZH_LOGS_DIR"] = str(self.dir / "logs")
        self.pdf = self.dir / "sample.pdf"
        _make_pdf(self.pdf, 3)
        self.win = MainWindow()
        self.win.show()
        self.app.processEvents()
        self.page = self.win.translate_page
        self.page.auto_open_check.setChecked(False)

    def tearDown(self):
        try:
            self.page.shutdown()
            self.win.hide()
            self.win.deleteLater()
            self.app.processEvents()
        except Exception:
            pass

    def test_product_constraints_and_service_panel(self):
        self.assertEqual(list(SERVICES.keys()), ["Bing", "Google", "AI"])
        self.assertEqual([self.page.service_combo.itemText(i)
                          for i in range(self.page.service_combo.count())],
                         ["Bing", "Google", "AI"])
        # 无快捷键、无菜单栏功能项
        self.assertEqual(self.win.menuBar().actions(), [])
        self.assertEqual(self.page.findChildren(QShortcut), [])
        self.assertFalse(hasattr(self.page, "history_btn"))
        self.assertFalse(hasattr(self.page, "settings_btn"))

        self.page.service_panel.set_service("Bing")
        self.app.processEvents()
        self.assertFalse(self.page.prompt_edit.isEnabled())
        self.assertFalse(self.page.glossary_edit.isEnabled())
        self.assertEqual(self.page.service_panel.api_inputs(), {})

        self.page.service_panel.set_service("AI")
        self.app.processEvents()
        self.assertTrue(self.page.prompt_edit.isEnabled())
        self.assertTrue(self.page.glossary_edit.isEnabled())
        self.assertEqual(set(self.page.service_panel.api_inputs().keys()),
                         set(SERVICE_ENVS["AI"].keys()))

    def test_api_secret_encrypted_and_prompt_autosaved(self):
        self.page.service_panel.set_service("AI")
        self.app.processEvents()
        inputs = self.page.service_panel.api_inputs()
        inputs["OPENAILIKED_BASE_URL"].setText("http://127.0.0.1:9/v1")
        inputs["OPENAILIKED_API_KEY"].setText("sk-ui-secret")
        inputs["OPENAILIKED_MODEL"].setText("unit-model")
        self.page.prompt_edit.setPlainText("请翻译：$text")
        self.page.glossary_edit.setPlainText("A=B")
        self.page._on_service_config_changed()
        self.page.save_current_config()
        raw_text = self.cfg.read_text(encoding="utf-8")
        self.assertNotIn("sk-ui-secret", raw_text)
        raw = json.loads(raw_text)
        self.assertEqual(raw["service"], "AI")
        self.assertEqual(raw["prompt"], "请翻译：$text")
        self.assertEqual(raw["glossary"], "A=B")
        self.assertTrue(raw["api_configs"]["OPENAILIKED_API_KEY"].startswith(("dpapi:", "b64:")))
        self.assertEqual(UserConfigManager.get_api_value("OPENAILIKED_API_KEY"), "sk-ui-secret")

    def test_validation_blocks_bad_inputs_without_worker(self):
        self.page.load_single_file(str(self.pdf))
        self.assertTrue(_wait(self.app, lambda: self.page.page_count == 3))
        warnings = []

        def fake_warning(parent, title, text, *a, **k):
            warnings.append(text)
            return QMessageBox.Ok

        with patch.object(QMessageBox, "warning", side_effect=fake_warning):
            # AI 字段留空
            self.page.service_panel.set_service("AI")
            self.app.processEvents()
            self.page.start_translation()
            self.assertIsNone(self.page.worker)
            self.assertIn("未填写", warnings[-1])

            # 非法自定义页码范围，不能静默回退全文
            self.page.service_panel.set_service("Bing")
            self.app.processEvents()
            self.page.page_combo.setCurrentText("自定义")
            self.page.custom_page_edit.setText("abc")
            self.page.start_translation()
            self.assertIsNone(self.page.worker)
            self.assertIn("页码范围格式不正确", warnings[-1])

            self.page.custom_page_edit.setText("9")
            self.page.start_translation()
            self.assertIsNone(self.page.worker)
            self.assertIn("页码超出范围", warnings[-1])

            # 非法公式字体正则
            self.page.custom_page_edit.setText("1")
            self.page.vfont_edit.setText("(")
            self.page.start_translation()
            self.assertIsNone(self.page.worker)
            self.assertIn("公式字体正则无效", warnings[-1])

            # 非法提示词模板（AI 服务）
            self.page.vfont_edit.setText("")
            self.page.service_panel.set_service("AI")
            self.app.processEvents()
            inputs = self.page.service_panel.api_inputs()
            inputs["OPENAILIKED_BASE_URL"].setText("http://127.0.0.1:9/v1")
            inputs["OPENAILIKED_API_KEY"].setText("sk-x")
            inputs["OPENAILIKED_MODEL"].setText("m")
            self.page.prompt_edit.setPlainText("$")
            self.page.start_translation()
            self.assertIsNone(self.page.worker)
            self.assertIn("提示词模板无效", warnings[-1])
        self.assertFalse(self.page.is_busy())

    def test_pending_file_switches_after_cancel(self):
        pdf2 = self.dir / "second.pdf"
        _make_pdf(pdf2, 2)
        self.page.load_single_file(str(self.pdf))
        self.assertTrue(_wait(self.app, lambda: self.page.page_count == 3))
        self.page._pending_file = str(pdf2)
        self.page._set_state(_PageState.BUSY)
        self.page._on_canceled()
        self.assertFalse(self.page.is_busy())
        self.assertEqual(self.page.current_file, str(pdf2))
        self.assertTrue(_wait(self.app, lambda: self.page.page_count == 2))

    def test_finish_cancel_error_state_handlers(self):
        self.page.load_single_file(str(self.pdf))
        self.assertTrue(_wait(self.app, lambda: self.page.page_count == 3))
        mono = self.dir / "out" / "sample-mono.pdf"
        mono.parent.mkdir(parents=True, exist_ok=True)
        _make_pdf(mono, 1)

        # 取消不是错误：不弹窗，状态「已取消」
        with patch.object(QMessageBox, "critical") as critical:
            self.page._set_state(_PageState.BUSY)
            self.page._on_canceled()
            critical.assert_not_called()
        self.assertEqual(self.page.status_label.text(), "已取消")
        self.assertFalse(self.page.is_busy())

        # 完成：预览加载 mono，打开译文按钮可用
        self.page._set_state(_PageState.BUSY)
        self.page._on_finished({"mono": str(mono)})
        self.app.processEvents()
        self.assertEqual(self.page.status_label.text(), "翻译完成")
        self.assertTrue(self.page.open_output_btn.isEnabled())
        self.assertFalse(self.page.is_busy())

        # 错误：弹一次可读信息，状态「翻译失败」
        with patch.object(QMessageBox, "critical") as critical:
            self.page._set_state(_PageState.BUSY)
            self.page._on_error("出错了")
            critical.assert_called_once()
            self.assertEqual(critical.call_args[0][2], "出错了")
        self.assertEqual(self.page.status_label.text(), "翻译失败")
        self.assertFalse(self.page.is_busy())

    def test_preview_async_thumbnails_and_cache_budget(self):
        self.page.load_single_file(str(self.pdf))
        self.assertTrue(_wait(self.app, lambda: self.page.page_count == 3))
        self.assertTrue(self.page.preview._render_worker.isRunning())
        self.assertTrue(_wait(self.app, lambda: bool(self.page.preview._rendered)))
        self.page.preview.thumbs_btn.setChecked(True)
        self.assertTrue(_wait(self.app, lambda: self.page.preview._thumbs_ready))
        self.assertEqual(self.page.preview.thumb_list.count(), 3)

        # 缓存按字节预算淘汰
        cache = _PageCache(max_bytes=100 * 100 * 4 + 10)
        p1, p2 = QPixmap(100, 100), QPixmap(100, 100)
        cache.put("a", p1)
        self.assertIsNotNone(cache.get("a"))
        cache.put("b", p2)
        self.assertIsNotNone(cache.get("b"))
        self.assertIsNone(cache.get("a"))
        tiny = _PageCache(max_bytes=1)
        tiny.put("x", p1)
        self.assertIsNone(tiny.get("x"))

    def test_import_export_guards(self):
        big = self.dir / "big.txt"
        big.write_bytes(b"a" * (1024 * 1024 + 1))
        with self.assertRaises(ValueError):
            self.page._read_text_import(str(big))
        bad = self.dir / "bad.txt"
        bad.write_bytes(b"\xff\xfe\x00\x80")
        with self.assertRaises(ValueError):
            self.page._read_text_import(str(bad))
        out = self.dir / "export.txt"
        out.write_text("old", encoding="utf-8")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            self.assertFalse(self.page._write_text_export(str(out), "new", "导出"))
        self.assertEqual(out.read_text(encoding="utf-8"), "old")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.assertTrue(self.page._write_text_export(str(out), "new", "导出"))
        self.assertEqual(out.read_text(encoding="utf-8"), "new")


def tearDownModule():
    try:
        shutil.rmtree(_TMP, ignore_errors=True)
    except Exception:
        pass


if __name__ == "__main__":
    unittest.main()