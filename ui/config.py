# -*- coding: utf-8 -*-
"""用户配置：读写 ``~/pdf2zh_gui_config.json``。

沿用旧版 Windows GUI 的配置格式，升级后已填的 API Key、语言、输出模式等
不丢。API Key 等敏感字段按旧格式做 base64 编码存储（与旧版双向兼容）。
"""
import base64
import json
from pathlib import Path

CONFIG_FILE = Path.home() / "pdf2zh_gui_config.json"


class UserConfigManager:
    """用户配置的读写与敏感字段编解码。"""

    @staticmethod
    def load_config() -> dict:
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    return data if isinstance(data, dict) else {}
            except Exception as e:
                print(f"加载配置失败: {e}")
        return {}

    @staticmethod
    def save_config(config: dict) -> bool:
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(config, f, indent=2, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"保存配置失败: {e}")
            return False

    @staticmethod
    def encode_sensitive(value: str) -> str:
        if not value:
            return ""
        return base64.b64encode(value.encode("utf-8")).decode("utf-8")

    @staticmethod
    def decode_sensitive(value: str) -> str:
        if not value:
            return ""
        try:
            return base64.b64decode(value.encode("utf-8")).decode("utf-8")
        except Exception:
            return ""

    @staticmethod
    def get_api_value(env_name: str, default: str = "") -> str:
        """读 AI 服务某个字段（如 OPENAILIKED_API_KEY）保存的值。"""
        api_configs = (UserConfigManager.load_config() or {}).get("api_configs") or {}
        raw = api_configs.get(env_name)
        if not raw:
            return default
        return UserConfigManager.decode_sensitive(raw) or default
