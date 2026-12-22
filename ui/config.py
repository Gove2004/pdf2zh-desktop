# -*- coding: utf-8 -*-
"""用户配置：读写 ``~/pdf2zh_gui_config.json``。

- 兼容旧版 JSON 结构与 base64 编码；
- Windows 下新写入的敏感字段使用当前用户 DPAPI 加密（``dpapi:`` 前缀），
  其他平台退化为可逆编码并明确提示其局限；
- 原子写入（临时文件 + os.replace）并保留 ``.bak`` 备份，配置损坏时可恢复；
- 进程内缓存 + 线程锁，避免多处读-改-写互相覆盖。
"""
from __future__ import annotations

import base64
import copy
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import app_paths

logger = logging.getLogger(__name__)

CONFIG_FILE = app_paths.config_file()

_LOCK = threading.RLock()
_CACHE_PATH: str | None = None
_CACHE_DATA: dict | None = None


# ── Windows DPAPI（ctypes，无需额外依赖）────────────────────────────────────
if sys.platform == "win32":
    import ctypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]
else:
    _DATA_BLOB = None


def _dpapi_protect(data: bytes) -> bytes | None:
    if sys.platform != "win32" or _DATA_BLOB is None:
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        in_blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptProtectData(
            ctypes.byref(in_blob), "pdf2zh", None, None, None, 0x01, ctypes.byref(out_blob)
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _dpapi_unprotect(data: bytes) -> bytes | None:
    if sys.platform != "win32" or _DATA_BLOB is None:
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        in_blob = _DATA_BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0x01, ctypes.byref(out_blob)
        )
        if not ok:
            return None
        try:
            return ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
    except Exception:
        return None


def _restrict_permissions(path: Path) -> None:
    """尽量收紧配置文件权限；失败不影响读写。"""
    if os.environ.get("PDF2ZH_SKIP_ACL"):
        return
    try:
        if os.name == "nt":
            user = os.environ.get("USERNAME")
            if not user:
                return
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=5, check=False, creationflags=creationflags,
            )
        else:
            os.chmod(path, 0o600)
    except Exception:
        pass


def _backup_if_valid(path: Path) -> None:
    try:
        if not path.exists():
            return
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            shutil.copy2(path, path.with_name(path.name + ".bak"))
    except Exception:
        pass


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _backup_if_valid(path)
    fd, tmp_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(str(tmp_path), str(path))
        _restrict_permissions(path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


class UserConfigManager:
    """用户配置的读写与敏感字段编解码。"""

    @staticmethod
    def _config_path() -> Path:
        # 测试时可直接改 CONFIG_FILE，或提前设置 PDF2ZH_CONFIG_FILE 环境变量
        return Path(CONFIG_FILE)

    @staticmethod
    def load_config(force: bool = False) -> dict:
        global _CACHE_PATH, _CACHE_DATA
        path = UserConfigManager._config_path()
        with _LOCK:
            if not force and _CACHE_DATA is not None and _CACHE_PATH == str(path):
                return copy.deepcopy(_CACHE_DATA)
            data: dict = {}
            loaded = False
            if path.exists():
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        parsed = json.load(f)
                    if isinstance(parsed, dict):
                        data = parsed
                        loaded = True
                except Exception as e:
                    logger.warning("加载配置失败，尝试备份恢复：%s", e)
                    try:
                        broken = path.with_name(
                            path.stem + ".broken.json"
                        )
                        if path.exists():
                            os.replace(str(path), str(broken))
                    except OSError:
                        pass
            if not loaded:
                backup = path.with_name(path.name + ".bak")
                if backup.exists():
                    try:
                        with open(backup, "r", encoding="utf-8") as f:
                            parsed = json.load(f)
                        if isinstance(parsed, dict):
                            data = parsed
                            logger.info("已从配置备份恢复：%s", backup)
                    except Exception as e:
                        logger.warning("配置备份也不可读：%s", e)
            _CACHE_PATH = str(path)
            _CACHE_DATA = data
            return copy.deepcopy(data)

    @staticmethod
    def save_config(config: dict) -> bool:
        global _CACHE_PATH, _CACHE_DATA
        path = UserConfigManager._config_path()
        if not isinstance(config, dict):
            return False
        with _LOCK:
            try:
                _atomic_write(path, config)
                _CACHE_PATH = str(path)
                _CACHE_DATA = copy.deepcopy(config)
                return True
            except Exception as e:
                logger.warning("保存配置失败：%s", e)
                print(f"保存配置失败: {e}")
                return False

    @staticmethod
    def update_config(mutator) -> bool:
        """在锁内完成读-改-写，减少多信号并发保存时的互相覆盖。"""
        with _LOCK:
            data = UserConfigManager.load_config()
            result = mutator(data)
            if isinstance(result, dict):
                data = result
            return UserConfigManager.save_config(data)

    @staticmethod
    def encode_sensitive(value: str) -> str:
        if not value:
            return ""
        raw = value.encode("utf-8")
        protected = _dpapi_protect(raw)
        if protected is not None:
            return "dpapi:" + base64.b64encode(protected).decode("utf-8")
        return "b64:" + base64.b64encode(raw).decode("utf-8")

    @staticmethod
    def decode_sensitive(value: str) -> str:
        if not value:
            return ""
        try:
            if value.startswith("dpapi:"):
                decoded = base64.b64decode(value[6:].encode("utf-8"))
                raw = _dpapi_unprotect(decoded)
                return raw.decode("utf-8") if raw is not None else ""
            if value.startswith("b64:"):
                value = value[4:]
            return base64.b64decode(value.encode("utf-8")).decode("utf-8")
        except Exception:
            return ""

    @staticmethod
    def is_encrypted(value: str) -> bool:
        return bool(value and value.startswith("dpapi:"))

    @staticmethod
    def get_api_value(env_name: str, default: str = "") -> str:
        """读 AI 服务某个字段（如 OPENAILIKED_API_KEY）保存的值。"""
        api_configs = (UserConfigManager.load_config() or {}).get("api_configs") or {}
        raw = api_configs.get(env_name)
        if not raw:
            return default
        return UserConfigManager.decode_sensitive(raw) or default