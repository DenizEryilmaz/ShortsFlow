"""Centralized typed configuration contract for ShortsFlow (SF-002 / SF-006)."""
from __future__ import annotations

import ipaddress
import os
from dataclasses import dataclass
from urllib.parse import urlparse

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8010
DEFAULT_LLM_BASE_URL = "http://127.0.0.1:11434/v1"
DEFAULT_LLM_MODEL = "qwen3-vl:8b-instruct"
DEFAULT_LLM_TIMEOUT = 600.0
DEFAULT_LLM_MAX_TOKENS = 2048
DEFAULT_COMFY_URL = "http://127.0.0.1:8188"
DEFAULT_LIPSYNC_URL = "http://127.0.0.1:8192"

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _env_first(*names: str, default: str = "") -> str:
    """Return the first non-empty environment variable value following deterministic precedence."""
    for name in names:
        raw = os.environ.get(name)
        if raw is not None and raw.strip() != "":
            return raw.strip()
    return default


def _validate_http_url(url: str, label: str) -> str:
    cleaned = url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Geçersiz {label} URL değeri: '{url}'. http:// veya https:// ile başlamalıdır.")
    return cleaned


def _parse_positive_float(raw: str, label: str) -> float:
    try:
        value = float(raw)
    except ValueError as exc:
        raise ValueError(f"Geçersiz {label} sayısal değeri: '{raw}'.") from exc
    if value <= 0:
        raise ValueError(f"{label} sıfırdan büyük olmalıdır.")
    return value


def _parse_int(raw: str, label: str, minimum: int, maximum: int) -> int:
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(f"Geçersiz {label} tamsayı değeri: '{raw}'.") from exc
    if value < minimum or value > maximum:
        raise ValueError(f"{label} {minimum}..{maximum} aralığında olmalıdır.")
    return value


@dataclass(frozen=True)
class StudioConfig:
    host: str
    port: int
    allow_remote: bool
    demo_mode: bool
    llm_provider: str
    llm_base_url: str
    llm_model: str
    llm_api_key: str
    llm_timeout: float
    llm_max_tokens: int
    llm_think: bool
    comfy_url: str
    lipsync_cmd: str
    lipsync_url: str
    scheduler_policy: str = "stage_batching"

    def redacted_dict(self) -> dict:
        return {
            "host": self.host,
            "port": self.port,
            "allow_remote": self.allow_remote,
            "demo_mode": self.demo_mode,
            "scheduler_policy": self.scheduler_policy,
            "llm_provider": self.llm_provider,
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "llm_api_key": "***" if self.llm_api_key else "",
            "llm_timeout": self.llm_timeout,
            "llm_max_tokens": self.llm_max_tokens,
            "llm_think": self.llm_think,
            "comfy_url": self.comfy_url,
            "lipsync_configured": bool(self.lipsync_cmd),
            "lipsync_url": self.lipsync_url,
        }


def get_config() -> StudioConfig:
    """Resolve effective configuration with deterministic STUDIO_* > legacy fallback precedence."""
    host = _env_first("STUDIO_HOST", default=DEFAULT_HOST)
    port = _parse_int(_env_first("STUDIO_PORT", default=str(DEFAULT_PORT)), "STUDIO_PORT", 1, 65535)
    allow_remote = _env_first("STUDIO_ALLOW_REMOTE", default="0").lower() in ("1", "true", "yes")
    demo_mode = _env_first("STUDIO_DEMO_MODE", default="0").lower() in ("1", "true", "yes")

    llm_provider = _env_first("STUDIO_LLM_PROVIDER", "LLM_PROVIDER", default="ollama").lower()
    llm_base_url = _validate_http_url(
        _env_first("STUDIO_LLM_BASE_URL", "LLM_BASE_URL", default=DEFAULT_LLM_BASE_URL),
        "STUDIO_LLM_BASE_URL",
    )
    llm_model = _env_first("STUDIO_LLM_MODEL", "LLM_MODEL", default=DEFAULT_LLM_MODEL)
    llm_api_key = _env_first("STUDIO_LLM_API_KEY", "LLM_API_KEY", default="ollama")
    llm_timeout = _parse_positive_float(
        _env_first("STUDIO_LLM_TIMEOUT", "LLM_TIMEOUT", default=str(DEFAULT_LLM_TIMEOUT)),
        "STUDIO_LLM_TIMEOUT",
    )
    llm_max_tokens = _parse_int(
        _env_first("STUDIO_LLM_MAX_TOKENS", "LLM_MAX_TOKENS", default=str(DEFAULT_LLM_MAX_TOKENS)),
        "STUDIO_LLM_MAX_TOKENS",
        64,
        65536,
    )
    llm_think = _env_first("STUDIO_LLM_THINK", "LLM_THINK", default="0").lower() in ("1", "true", "yes")

    comfy_url = _validate_http_url(
        _env_first("STUDIO_COMFY_URL", default=DEFAULT_COMFY_URL),
        "STUDIO_COMFY_URL",
    )
    lipsync_cmd = _env_first("STUDIO_LIPSYNC_CMD", default="")
    lipsync_url_raw = _env_first("STUDIO_LIPSYNC_URL", default=DEFAULT_LIPSYNC_URL)
    lipsync_url = _validate_http_url(lipsync_url_raw, "STUDIO_LIPSYNC_URL") if lipsync_url_raw else ""
    scheduler_policy = _env_first("STUDIO_SCHEDULER_POLICY", default="stage_batching").lower()
    if scheduler_policy not in ("stage_batching", "sequential", "resource_aware"):
        raise ValueError(
            f"Geçersiz STUDIO_SCHEDULER_POLICY='{scheduler_policy}'. "
            "Desteklenen değerler: stage_batching, sequential, resource_aware."
        )

    return StudioConfig(
        host=host,
        port=port,
        allow_remote=allow_remote,
        demo_mode=demo_mode,
        llm_provider=llm_provider,
        llm_base_url=llm_base_url,
        llm_model=llm_model,
        llm_api_key=llm_api_key,
        llm_timeout=llm_timeout,
        llm_max_tokens=llm_max_tokens,
        llm_think=llm_think,
        comfy_url=comfy_url,
        lipsync_cmd=lipsync_cmd,
        lipsync_url=lipsync_url,
        scheduler_policy=scheduler_policy,
    )


def is_demo_mode() -> bool:
    return _env_first("STUDIO_DEMO_MODE", default="0").lower() in ("1", "true", "yes")


def is_loopback_host(host: str) -> bool:
    cleaned = (host or "").strip().lower()
    if cleaned in LOOPBACK_HOSTS:
        return True
    try:
        return ipaddress.ip_address(cleaned).is_loopback
    except ValueError:
        return False


def validate_bind_host() -> str:
    """Enforce local-first security boundary: require explicit STUDIO_ALLOW_REMOTE=1 for non-loopback bind."""
    cfg = get_config()
    if not is_loopback_host(cfg.host) and not cfg.allow_remote:
        raise ValueError(
            f"Güvenlik sınırı: STUDIO_HOST='{cfg.host}' loopback dışı bir adrestir. "
            "ShortsFlow yerleşik kimlik doğrulama içermez; ağa açmak için açıkça STUDIO_ALLOW_REMOTE=1 tanımlayın."
        )
    return cfg.host
