"""Per-user model settings for the installed Windows desktop."""

import ctypes
import json
import os
import tempfile
from ctypes import wintypes
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator


class DesktopModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    provider: Literal["demo", "openai_compatible", "local"] = "demo"
    base_url: str = Field(default="", max_length=500)
    model: str = Field(default="", max_length=200)
    api_key: SecretStr = Field(default=SecretStr(""), max_length=1024)

    @model_validator(mode="after")
    def check_address(self):
        if self.provider == "demo":
            self.base_url = self.model = ""
            self.api_key = SecretStr("")
            return self
        url = urlsplit(self.base_url)
        if not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Enter a model base URL without credentials, a query or a fragment")
        if url.port == 0:
            raise ValueError("Enter a valid model port")
        if not self.model:
            raise ValueError("Enter a model name")
        if self.provider == "local":
            if url.scheme != "http" or url.hostname not in {"127.0.0.1", "localhost", "::1"}:
                raise ValueError("Local models require a loopback HTTP address")
        elif url.scheme != "https" or not self.api_key.get_secret_value().strip():
            raise ValueError("Compatible API requires HTTPS and an API key")
        return self

    def environment(self) -> dict[str, str]:
        return {
            "AI_PROVIDER": self.provider,
            "AGENT_MODEL_PROVIDER": self.provider,
            "AI_BASE_URL": self.base_url or "https://api.deepseek.com",
            "AI_MODEL": self.model or "demo",
            "AGENT_MODEL_NAME": self.model,
            "AI_API_KEY": self.api_key.get_secret_value().strip() or (
                "ollama" if self.provider == "local" else ""
            ),
            "MODEL_ROLE_BINDINGS": "",
            "AI_FAILURE_POLICY": "strict",
        }


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("pointer", ctypes.c_void_p)]


def _dpapi(data: bytes, *, encrypt: bool) -> bytes:
    # DPAPI uses the current Windows user's profile and disallows system prompts.
    buffer = ctypes.create_string_buffer(data)
    source = _Blob(len(data), ctypes.addressof(buffer))
    target = _Blob()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    operation = crypt32.CryptProtectData if encrypt else crypt32.CryptUnprotectData
    operation.argtypes = [
        ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
        ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob),
    ]
    operation.restype = wintypes.BOOL
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.pointer, target.size)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free.restype = ctypes.c_void_p
        free(target.pointer)


def load(path: Path) -> DesktopModelSettings:
    if not path.exists():
        return DesktopModelSettings()
    with path.open("rb") as file:
        sealed = file.read(16_385)
    if len(sealed) > 16_384:
        raise ValueError("Desktop model settings are too large")
    return DesktopModelSettings.model_validate_json(_dpapi(sealed, encrypt=False))


def save(path: Path, settings: DesktopModelSettings) -> None:
    payload = settings.model_dump(exclude={"api_key"})
    payload["api_key"] = settings.api_key.get_secret_value()
    sealed = _dpapi(json.dumps(payload, ensure_ascii=False).encode("utf-8"), encrypt=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".desktop-model-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(sealed)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)
