"""Active LLM provider configuration resolution (single source of truth).

Resolves the active provider profile saved in ``datamind_meta.app_settings``
(with environment variable fallback) via ``settings_store.resolve_profile_values``,
projecting it to both the legacy ``NEW_API_*`` settings dict and the provider
transport ``profile`` dict.
"""
from __future__ import annotations

import os

from ..providers import OPENAI
from ..settings_store import active_profile, resolve_profile_values


def settings() -> dict:
    """模型接入配置：页面保存的 app_settings 优先，环境变量只作兜底。

    统一走 ``settings_store.resolve_profile_values()``（与 ``api.resolve_profile()``
    同一份实现），本函数把结果投影为 ``NEW_API_*`` 兼容键名，保证探活与所有问答链路一致。
    """
    values = {
        k: v for k, v in os.environ.items()
        if k.startswith("DATAMIND_") or k.startswith("NEW_API_")
    }
    try:
        stored = active_profile()
    except Exception:
        stored = {}
    resolved = resolve_profile_values(stored=stored)
    values["NEW_API_PROTOCOL"] = resolved["protocol"]
    values["NEW_API_BASE_URL"] = resolved["base_url"]
    values["NEW_API_MODEL"] = resolved["model"]
    values["NEW_API_MAX_TOKENS"] = resolved["max_tokens"]
    values["NEW_API_TIMEOUT"] = resolved["timeout_s"]
    values["NEW_API_AUTH_STYLE"] = resolved["auth_style"]
    values["NEW_API_HEADERS"] = resolved["headers"]
    values["NEW_API_PROXY"] = resolved["proxy"]
    if resolved["api_key"]:
        values["NEW_API_KEY"] = resolved["api_key"]
    if resolved["name"]:
        values["MODEL_PROFILE_NAME"] = resolved["name"]
    values["MODEL_CONFIG_SOURCE"] = resolved["source"]
    return values


def model_profile(cfg: dict | None = None) -> dict:
    """Project ``settings()`` into the dict consumed by ``datamind.providers``."""
    cfg = cfg if cfg is not None else settings()
    return {
        "protocol": cfg.get("NEW_API_PROTOCOL") or OPENAI,
        "base_url": cfg.get("NEW_API_BASE_URL"),
        "model": cfg.get("NEW_API_MODEL"),
        "api_key": cfg.get("NEW_API_KEY") or "",
        "max_tokens": cfg.get("NEW_API_MAX_TOKENS") or 0,
        "timeout_s": cfg.get("NEW_API_TIMEOUT"),
        "auth_style": cfg.get("NEW_API_AUTH_STYLE") or "both",
        "headers": cfg.get("NEW_API_HEADERS") or {},
        "proxy": cfg.get("NEW_API_PROXY") or "",
    }
