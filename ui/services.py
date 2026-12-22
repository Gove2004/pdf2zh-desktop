# -*- coding: utf-8 -*-
"""翻译服务常量、语言/页面选项与连接测试线程（纯 UI 侧，不引入额外依赖）。"""
from __future__ import annotations

import logging

from PyQt5.QtCore import QThread, pyqtSignal

logger = logging.getLogger(__name__)

# 翻译服务（显示名 → (翻译器类名, 说明)）。只有 Bing、Google、AI（OpenAI 兼容接口，无预设）。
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
# 直接写在这里，启动时不用为了读 translator 类的 envs 属性去 import 整个 translator/openai（实测 ~3 秒）。
SERVICE_ENVS = {
    "Bing": {},
    "Google": {},
    "AI": {
        "OPENAILIKED_BASE_URL": "https://…/v1",
        "OPENAILIKED_API_KEY": "",
        "OPENAILIKED_MODEL": "填写模型名",
    },
}

LANG_MAP = {
    "自动识别": "auto", "简体中文": "zh", "繁体中文": "zh-TW", "English": "en",
    "Japanese": "ja", "Korean": "ko", "French": "fr", "German": "de", "Russian": "ru",
    "Spanish": "es", "Italian": "it", "Portuguese": "pt", "Arabic": "ar",
    "Turkish": "tr", "Thai": "th", "Vietnamese": "vi", "Indonesian": "id",
    "Malay": "ms", "Hindi": "hi", "Dutch": "nl", "Polish": "pl", "Swedish": "sv",
}

PAGE_OPTIONS = {
    "全部页面": None,
    "仅首页": [0],
    "前5页": list(range(5)),
    "自定义": "custom",
}


def friendly_env(env_name: str) -> str:
    if env_name.endswith("_API_KEY"):
        return "API 密钥"
    if env_name.endswith("_BASE_URL"):
        return "API 地址"
    if env_name.endswith("_MODEL"):
        return "模型"
    return env_name


class TestConnWorker(QThread):
    """用「hello」试翻一次，检查当前服务配置是否可用。"""

    done = pyqtSignal(bool, str)

    def __init__(self, translator_class, envs, parent=None):
        super().__init__(parent)
        self._cls = translator_class
        self._envs = envs

    def run(self):
        try:
            # 只补上超时/重试补丁，不重置全局翻译任务状态（可与正在进行的翻译并存）
            from pdf2zh import net_policy
            net_policy._patch_openai(net_policy.DEFAULT_TIMEOUT, net_policy.DEFAULT_SDK_RETRIES)
            net_policy._patch_requests(net_policy.DEFAULT_TIMEOUT)
            tr = self._cls(lang_in="en", lang_out="zh", model="", envs=self._envs)
            # 直接调用 do_translate：绕过可能残留全局中止/取消状态的 translate 包装层与缓存
            out = tr.do_translate("hello")
            if out and str(out).strip():
                self.done.emit(True, f'连接成功："hello" → "{str(out).strip()[:40]}"')
            else:
                self.done.emit(False, "服务返回了空结果，请检查配置")
        except Exception as e:
            try:
                from pdf2zh.net_policy import classify
                _, reason = classify(e)
            except Exception:
                reason = f"{type(e).__name__}: {str(e)[:200]}"
            logger.info("连接测试失败：%s: %s", type(e).__name__, e)
            self.done.emit(False, f"无法连接：{reason}")