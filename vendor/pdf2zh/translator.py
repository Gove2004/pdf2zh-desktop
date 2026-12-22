import html
import json
import logging
import os
import re
import threading
import time
import unicodedata
from copy import copy
from string import Template
from typing import cast
import openai
import requests


from pdf2zh.cache import TranslationCache
from pdf2zh.config import ConfigManager


logger = logging.getLogger(__name__)

_SECRET_KEY_MARKERS = ("API_KEY", "TOKEN", "SECRET", "PASSWORD")


def _is_secret_key(key: str) -> bool:
    upper = str(key).upper()
    return any(marker in upper for marker in _SECRET_KEY_MARKERS)


def _split_text(text: str, limit: int) -> list[str]:
    """按空白/换行切分长文本，尽量不截断单词，单块不超过 limit。"""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while len(rest) > limit:
        cut = rest.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = rest.rfind(" ", 0, limit)
        if cut < limit // 2:
            cut = limit
        piece = rest[:cut].strip()
        if piece:
            chunks.append(piece)
        rest = rest[cut:].lstrip()
    if rest:
        chunks.append(rest)
    return chunks


def remove_control_characters(s):
    return "".join(ch for ch in s if unicodedata.category(ch)[0] != "C")


class BaseTranslator:
    name = "base"
    envs = {}
    lang_map: dict[str, str] = {}
    CustomPrompt = False

    def __init__(self, lang_in: str, lang_out: str, model: str, ignore_cache: bool):
        lang_in = self.lang_map.get(lang_in.lower(), lang_in)
        lang_out = self.lang_map.get(lang_out.lower(), lang_out)
        self.lang_in = lang_in
        self.lang_out = lang_out
        self.model = model
        self.ignore_cache = ignore_cache

        self.cache = TranslationCache(
            self.name,
            {
                "lang_in": lang_in,
                "lang_out": lang_out,
                "model": model,
            },
        )

    def set_envs(self, envs):
        # Detach from self.__class__.envs
        # Cannot use self.envs = copy(self.__class__.envs)
        # because if set_envs called twice, the second call will override the first call
        self.envs = copy(self.envs)
        stored = ConfigManager.get_translator_by_name(self.name)
        if isinstance(stored, dict):
            # 只采用非敏感历史配置；敏感字段不再从核心配置读取或写回。
            for key, value in stored.items():
                if not _is_secret_key(key):
                    self.envs[key] = value
        for key in list(self.envs.keys()):
            if key in os.environ:
                self.envs[key] = os.environ[key]
        if envs is not None:
            for key, value in envs.items():
                self.envs[key] = value
        safe_envs = {
            k: v for k, v in self.envs.items()
            if not _is_secret_key(k)
        }
        ConfigManager.set_translator_by_name(self.name, safe_envs)

    def add_cache_impact_parameters(self, k: str, v):
        """
        Add parameters that affect the translation quality to distinguish the translation effects under different parameters.
        :param k: key
        :param v: value
        """
        self.cache.add_params(k, v)

    def translate(self, text: str, ignore_cache: bool = False) -> str:
        """
        Translate the text, and the other part should call this method.
        :param text: text to translate
        :return: translated text
        """
        if not (self.ignore_cache or ignore_cache):
            cache = self.cache.get(text)
            if cache is not None:
                return cache

        translation = self.do_translate(text)
        if not isinstance(translation, str) or not translation.strip():
            logger.warning("翻译服务返回空结果，已保留原文（不写入缓存）")
            return text
        self.cache.set(text, translation)
        return translation

    def do_translate(self, text: str) -> str:
        """
        Actual translate text, override this method
        :param text: text to translate
        :return: translated text
        """
        raise NotImplementedError

    def prompt(
        self, text: str, prompt_template: Template | None = None
    ) -> list[dict[str, str]]:
        try:
            return [
                {
                    "role": "user",
                    "content": cast(Template, prompt_template).safe_substitute(
                        {
                            "lang_in": self.lang_in,
                            "lang_out": self.lang_out,
                            "text": text,
                        }
                    ),
                }
            ]
        except AttributeError:  # `prompt_template` is None
            pass
        except Exception:
            logging.exception("Error parsing prompt, use the default prompt.")

        return [
            {
                "role": "user",
                "content": (
                    "You are a professional, authentic machine translation engine. "
                    "Only Output the translated text, do not include any other text."
                    "\n\n"
                    f"Translate the following markdown source text to {self.lang_out}. "
                    "Keep the formula notation {v*} unchanged. "
                    "Output translation directly without any additional text."
                    "\n\n"
                    f"Source Text: {text}"
                    "\n\n"
                    "Translated Text:"
                ),
            },
        ]

    def __str__(self):
        return f"{self.name} {self.lang_in} {self.lang_out} {self.model}"

    def get_rich_text_left_placeholder(self, id: int):
        return f"<b{id}>"

    def get_rich_text_right_placeholder(self, id: int):
        return f"</b{id}>"

    def get_formular_placeholder(self, id: int):
        return self.get_rich_text_left_placeholder(
            id
        ) + self.get_rich_text_right_placeholder(id)


class GoogleTranslator(BaseTranslator):
    name = "google"
    lang_map = {"zh": "zh-CN"}

    def __init__(self, lang_in, lang_out, model, ignore_cache=False, **kwargs):
        super().__init__(lang_in, lang_out, model, ignore_cache)
        self.session = requests.Session()
        self.endpoint = "https://translate.google.com/m"
        self.headers = {
            "User-Agent": "Mozilla/4.0 (compatible;MSIE 6.0;Windows NT 5.1;SV1;.NET CLR 1.1.4322;.NET CLR 2.0.50727;.NET CLR 3.0.04506.30)"  # noqa: E501
        }

    _MAX_QUERY = 4500

    def _translate_chunk(self, text: str) -> str:
        response = self.session.get(
            self.endpoint,
            params={"tl": self.lang_out, "sl": self.lang_in, "q": text},
            headers=self.headers,
        )
        re_result = re.findall(
            r'(?s)class="(?:t0|result-container)">(.*?)<', response.text
        )
        if response.status_code == 400:
            result = "IRREPARABLE TRANSLATION ERROR"
        else:
            response.raise_for_status()
            if not re_result:
                raise ValueError("Google 翻译返回内容格式异常")
            result = html.unescape(re_result[0])
        return remove_control_characters(result)

    def do_translate(self, text):
        # Google 网页接口单次上限约 5000 字符：超长文本分块翻译，避免直接截断丢内容
        pieces = _split_text(text, self._MAX_QUERY)
        if len(pieces) > 1:
            logger.info("Google 翻译文本过长（%d 字符），拆分为 %d 段", len(text), len(pieces))
        return "\n".join(self._translate_chunk(p) for p in pieces)


class BingTranslator(BaseTranslator):
    # https://github.com/immersive-translate/old-immersive-translate/blob/6df13da22664bea2f51efe5db64c63aca59c4e79/src/background/translationService.js
    name = "bing"
    # v2.3.41: 源语言选「自动识别」时界面传 "auto"（Mac 版传 ""），Bing 只认 "auto-detect"，
    # 其它写法一律返回错误对象（KeyError: 0），整篇保持原文。
    lang_map = {"zh": "zh-Hans", "auto": "auto-detect", "": "auto-detect"}

    _MAX_QUERY = 900
    _SID_TTL = 600.0

    def __init__(self, lang_in, lang_out, model, ignore_cache=False, **kwargs):
        super().__init__(lang_in, lang_out, model, ignore_cache)
        self.session = requests.Session()
        self.endpoint = "https://www.bing.com/translator"
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",  # noqa: E501
        }
        self._sid_lock = threading.Lock()
        self._sid_cache = None
        self._sid_at = 0.0

    def find_sid(self):
        response = self.session.get(self.endpoint)
        response.raise_for_status()
        url = response.url[:-10]
        ig = re.findall(r"\"ig\":\"(.*?)\"", response.text)[0]
        iid = re.findall(r"data-iid=\"(.*?)\"", response.text)[-1]
        key, token = re.findall(
            r"params_AbusePreventionHelper\s=\s\[(.*?),\"(.*?)\",", response.text
        )[0]
        return url, ig, iid, key, token

    def _get_sid(self, force_refresh: bool = False):
        with self._sid_lock:
            now = time.monotonic()
            if (not force_refresh and self._sid_cache is not None
                    and now - self._sid_at < self._SID_TTL):
                return self._sid_cache
            self._sid_cache = self.find_sid()
            self._sid_at = now
            return self._sid_cache

    def _translate_chunk(self, text: str) -> str:
        url, ig, iid, key, token = self._get_sid()
        response = self.session.post(
            f"{url}ttranslatev3?IG={ig}&IID={iid}",
            data={
                "fromLang": self.lang_in,
                "to": self.lang_out,
                "text": text,
                "token": token,
                "key": key,
            },
            headers=self.headers,
        )
        response.raise_for_status()
        return response.json()[0]["translations"][0]["text"]

    def do_translate(self, text):
        pieces = _split_text(text, self._MAX_QUERY)
        if len(pieces) > 1:
            logger.info("Bing 翻译文本过长（%d 字符），拆分为 %d 段", len(text), len(pieces))
        results = []
        for piece in pieces:
            try:
                results.append(self._translate_chunk(piece))
            except (KeyError, IndexError):
                # token 可能过期：刷新一次再试
                self._get_sid(force_refresh=True)
                results.append(self._translate_chunk(piece))
        return "\n".join(results)


# v2.3.6: 清洗模型多输出的"非译文"(译者注/前言/思考块)。
# 弱模型或推理类模型常无视"只输出译文", 会加 (注：...)、"译文："前言、<think> 等。
_MT_NOTE_RE = re.compile(
    r"\s*[（(]\s*(注|註|译者注|譯者註|译注|譯注|Note|N\.?B\.?)\s*[：:].*$",
    re.DOTALL | re.IGNORECASE,
)
_MT_PREAMBLE_RE = re.compile(
    r"^\s*(译文|译|翻译|Translation|Translated text)\s*[：:]\s*", re.IGNORECASE
)
_MT_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def _strip_mt_artifacts(text):
    """去掉模型多加的译者注/前言/思考块; 只删带明确"注/Note"标记的结构, 不碰正文合法括号。"""
    if not text or not isinstance(text, str):
        return text
    orig = text
    text = _MT_THINK_RE.sub("", text)
    text = _MT_PREAMBLE_RE.sub("", text)
    text = _MT_NOTE_RE.sub("", text)
    text = text.strip()
    return text if text else orig.strip()  # 清洗后为空则回退, 避免整段清没


class OpenAITranslator(BaseTranslator):
    # https://github.com/openai/openai-python
    name = "openai"
    envs = {
        "OPENAI_BASE_URL": "https://api.openai.com/v1",
        "OPENAI_API_KEY": None,
        "OPENAI_MODEL": "gpt-4o-mini",
    }
    CustomPrompt = True

    # v2.3.6: AI 服务（OpenAI 兼容接口，各种第三方网关）通用强约束 system prompt,
    # 显式禁止模型加译者注/前言/解释。
    _SYSTEM_PROMPT = (
        "You are a professional translation engine. Output ONLY the translated text — nothing else.\n"
        "STRICT RULES:\n"
        "1. NEVER add explanations, comments, annotations, or translator notes.\n"
        "2. NEVER add parenthetical remarks such as （注：…）, (注:…), (Note:…), or ［译者注：…］.\n"
        "3. NEVER add a prefix like '译文：', '翻译：', or 'Translation:'.\n"
        "4. NEVER comment on terminology or justify your word choices.\n"
        "5. Keep formula placeholders {v*} / {{v*}} exactly unchanged.\n"
        "6. Translate terms and short fragments directly and concisely — still translation only."
    )

    def prompt(self, text, prompt_template=None):
        # v2.3.6: 在 base 用户消息前加强约束 system message(无 system 则加, 已有则不重复→避免子类双 system)
        messages = super().prompt(text, prompt_template)
        sysp = getattr(self, "_SYSTEM_PROMPT", None)
        if sysp and not (messages and messages[0].get("role") == "system"):
            return [{"role": "system", "content": sysp}] + list(messages)
        return messages

    def __init__(
        self,
        lang_in,
        lang_out,
        model,
        base_url=None,
        api_key=None,
        envs=None,
        prompt=None,
        ignore_cache=False,
    ):
        self.set_envs(envs)
        if not model:
            model = self.envs["OPENAI_MODEL"]
        super().__init__(lang_in, lang_out, model, ignore_cache)
        self.options = {"temperature": 0}  # 随机采样可能会打断公式标记
        self.client = openai.OpenAI(
            base_url=base_url or self.envs["OPENAI_BASE_URL"],
            api_key=api_key or self.envs["OPENAI_API_KEY"],
        )
        self.prompttext = prompt
        self.add_cache_impact_parameters("temperature", self.options["temperature"])
        self.add_cache_impact_parameters("prompt", self.prompt("", self.prompttext))
        think_filter_regex = r"^<think>.+?\n*(</think>|\n)*(</think>)\n*"
        self.add_cache_impact_parameters("think_filter_regex", think_filter_regex)
        self.think_filter_regex = re.compile(think_filter_regex, flags=re.DOTALL)

    def do_translate(self, text) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            **self.options,
            messages=self.prompt(text, self.prompttext),
        )
        if not response.choices:
            if hasattr(response, "error"):
                raise ValueError("Error response from Service", response.error)
        # v2.3.5: content 可能为 None(思考模式偶发把结果全落 reasoning_content / 内容过滤) → 防 None.strip() 崩
        content = (response.choices[0].message.content or "").strip()
        content = self.think_filter_regex.sub("", content).strip()
        content = _strip_mt_artifacts(content)  # v2.3.6: 去模型多加的译者注/前言/思考块
        return content

    def get_formular_placeholder(self, id: int):
        return "{{v" + str(id) + "}}"

    def get_rich_text_left_placeholder(self, id: int):
        return self.get_formular_placeholder(id)

    def get_rich_text_right_placeholder(self, id: int):
        return self.get_formular_placeholder(id + 1)


class OpenAIlikedTranslator(OpenAITranslator):
    name = "openailiked"
    envs = {
        "OPENAILIKED_BASE_URL": None,
        "OPENAILIKED_API_KEY": None,
        "OPENAILIKED_MODEL": None,
    }
    CustomPrompt = True

    def __init__(
        self, lang_in, lang_out, model, envs=None, prompt=None, ignore_cache=False
    ):
        self.set_envs(envs)
        if self.envs["OPENAILIKED_BASE_URL"]:
            base_url = self.envs["OPENAILIKED_BASE_URL"]
        else:
            raise ValueError("The OPENAILIKED_BASE_URL is missing.")
        if not model:
            if self.envs["OPENAILIKED_MODEL"]:
                model = self.envs["OPENAILIKED_MODEL"]
            else:
                raise ValueError("The OPENAILIKED_MODEL is missing.")
        if self.envs["OPENAILIKED_API_KEY"] is None:
            api_key = "openailiked"
        else:
            api_key = self.envs["OPENAILIKED_API_KEY"]
        super().__init__(
            lang_in,
            lang_out,
            model,
            base_url=base_url,
            api_key=api_key,
            envs=None,
            prompt=prompt,
            ignore_cache=ignore_cache,
        )
        # prompt 已由父类在登记 cache_impact_parameters 之前设置；这里不要再次覆盖，
        # 否则缓存键会停留在默认提示词，修改提示词/术语库后会误命中旧译文。
        self.prompttext = prompt
