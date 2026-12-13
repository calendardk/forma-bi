"""Local encrypted persistence for AI provider keys (Windows DPAPI) and active settings."""

import base64
import ctypes
import json
import os
from pathlib import Path

from . import db

SETTINGS_FILENAME = "ai_settings.json"


def _settings_path() -> Path:
    return db.DATA / SETTINGS_FILENAME


def supports_secure_save() -> bool:
    return os.name == "nt"


def protect_text(text: str, decrypt: bool = False) -> str:
    if os.name != "nt":
        raise ValueError(
            "Lưu API key mã hóa chỉ hỗ trợ trên Windows. Hãy dùng khóa tạm hoặc biến môi trường."
        )

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_ubyte))]

    raw = base64.b64decode(text) if decrypt else text.encode("utf-8")
    buf = ctypes.create_string_buffer(raw)
    inp = Blob(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)))
    out = Blob()
    dll = ctypes.windll.crypt32
    fn = dll.CryptUnprotectData if decrypt else dll.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    if not fn(ctypes.byref(inp), None, None, None, None, 1, ctypes.byref(out)):
        raise ValueError("Không thể mã hóa/giải mã API key bằng Windows DPAPI.")
    try:
        result = ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)
    return result.decode("utf-8") if decrypt else base64.b64encode(result).decode("ascii")


def load_settings() -> dict:
    path = _settings_path()
    if not path.exists():
        return {"active_provider": "", "models": {}, "keys_dpapi": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"active_provider": "", "models": {}, "keys_dpapi": {}}
        return {
            "active_provider": str(data.get("active_provider") or ""),
            "models": dict(data.get("models") or {}),
            "keys_dpapi": dict(data.get("keys_dpapi") or {}),
        }
    except (OSError, ValueError):
        return {"active_provider": "", "models": {}, "keys_dpapi": {}}


def save_settings(data: dict) -> None:
    path = _settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def get_persisted_key(provider: str) -> str:
    token = load_settings()["keys_dpapi"].get(provider, "")
    if not token:
        return ""
    try:
        return protect_text(token, decrypt=True)
    except Exception:
        return ""


def has_persisted_key(provider: str) -> bool:
    return bool(load_settings()["keys_dpapi"].get(provider))


def set_persisted_key(provider: str, key: str) -> None:
    data = load_settings()
    if key:
        data["keys_dpapi"][provider] = protect_text(key, decrypt=False)
    else:
        data["keys_dpapi"].pop(provider, None)
    save_settings(data)


def get_saved_model(provider: str) -> str:
    return str(load_settings()["models"].get(provider) or "")


def set_saved_model(provider: str, model: str) -> None:
    data = load_settings()
    if model:
        data["models"][provider] = model
    else:
        data["models"].pop(provider, None)
    save_settings(data)


def get_active_provider() -> str:
    val = load_settings().get("active_provider", "")
    return val if val in ("local", "gemini", "openai") else ""


def set_active_provider(provider: str) -> None:
    if provider not in ("local", "gemini", "openai"):
        return
    data = load_settings()
    data["active_provider"] = provider
    save_settings(data)
