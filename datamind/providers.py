"""模型协议适配层：OpenAI 兼容 与 Anthropic Messages 两套协议。

页面「模型接入」保存的每个配置都带 protocol 字段，调用、探活、错误分类
全部走这里，问数引擎与探针不再各自拼请求。
"""
from __future__ import annotations

import json
import logging
import re
import time

import httpx

OPENAI = "openai"
ANTHROPIC = "anthropic"
PROTOCOLS = {OPENAI: "OpenAI 兼容", ANTHROPIC: "Anthropic Messages"}
ANTHROPIC_VERSION = "2023-06-01"

DEFAULT_TIMEOUT = 75.0
MODEL_LIST_TIMEOUT = 20.0
DEFAULT_MAX_TOKENS = 2048
CONNECT_TIMEOUT = 10.0
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

BALANCE_HINTS = ("quota", "balance", "insufficient", "欠费", "余额", "额度", "billing", "credit")


def normalize_base_url(base_url: str | None) -> str:
    """Accept what users paste: bare host, /v1, or a full endpoint."""
    base = (base_url or "").strip().strip('"').strip("'")
    for suffix in ("/chat/completions", "/messages", "/completions", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)]
    return base.rstrip("/")


VERSION_SEGMENT = re.compile(r"/v\d+(\.\d+)?$")


def endpoint(base_url: str, protocol: str, resource: str) -> str:
    """resource: chat | models.

    地址已经带版本段（/v1、/api/paas/v4、/api/v3）时直接拼接，否则补 /v1。
    这样 DeepSeek、百炼、智谱、火山方舟、Anthropic 官方与自建网关都能用同一种填法。
    """
    base = normalize_base_url(base_url)
    tail = {"chat": "messages" if protocol == ANTHROPIC else "chat/completions",
            "models": "models"}[resource]
    if VERSION_SEGMENT.search(base):
        return base + "/" + tail
    return base + "/v1/" + tail


def headers_for(profile: dict) -> dict:
    key = (profile.get("api_key") or "").strip()
    protocol = profile.get("protocol") or OPENAI
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if protocol == ANTHROPIC:
        headers["anthropic-version"] = ANTHROPIC_VERSION
        style = profile.get("auth_style") or "both"
        if style in {"x-api-key", "both"}:
            headers["x-api-key"] = key
        if style in {"bearer", "both"}:
            headers["Authorization"] = "Bearer " + key
    else:
        headers["Authorization"] = "Bearer " + key
    extra = profile.get("headers") or {}
    if isinstance(extra, dict):
        headers.update({str(k): str(v) for k, v in extra.items()})
    return headers


def _effective_max_tokens(profile: dict, max_tokens: int | None, *, hard_cap: bool = False) -> int:
    """Resolve output token budget without starving reasoning models.

    ``profile['max_tokens'] == 0`` explicitly means *unlimited* on OpenAI-compatible endpoints
    (required by reasoning models that spend tokens on ``reasoning_content`` before emitting
    visible ``content``). Callers' default budgets (e.g. ``rag_engine``'s 2200) must never clamp
    down a higher or unlimited profile budget; only explicit tiny probes (``hard_cap=True``)
    force a tight ceiling.
    """
    protocol = profile.get("protocol") or OPENAI
    raw_profile = profile.get("max_tokens")
    profile_limit = int(raw_profile or 0)
    caller_limit = int(max_tokens or 0)
    if hard_cap:
        return caller_limit or profile_limit
    if protocol != ANTHROPIC and raw_profile is not None and profile_limit == 0:
        return 0
    if profile_limit > 0 and caller_limit > 0:
        return max(profile_limit, caller_limit)
    return profile_limit or caller_limit


def build_chat_payload(profile: dict, system: str | None, user: str, *, max_tokens: int | None = None,
                       temperature: float | None = None, stream: bool = False,
                       hard_max_tokens: bool = False) -> dict:
    protocol = profile.get("protocol") or OPENAI
    limit = _effective_max_tokens(profile, max_tokens, hard_cap=hard_max_tokens)
    temp = 0 if temperature is None else temperature
    if protocol == ANTHROPIC:
        # Anthropic Messages 要求 max_tokens 必填
        payload = {"model": profile.get("model"), "max_tokens": limit or DEFAULT_MAX_TOKENS,
                   "temperature": temp, "messages": [{"role": "user", "content": user}]}
        if system:
            payload["system"] = system
        if stream:
            payload["stream"] = True
        return payload
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    payload = {"model": profile.get("model"), "temperature": temp, "stream": bool(stream), "messages": messages}
    if limit:
        payload["max_tokens"] = limit      # 0 = 不限制（推理型模型可自由输出）
    return payload


def parse_stream_delta(protocol: str, data: dict) -> tuple[str, str | None, str | None]:
    """Extract ``(text_delta, finish_reason, model_name)`` from one SSE JSON chunk.

    Never yields ``reasoning_content``: only visible content deltas reach the user draft.
    """
    if not isinstance(data, dict):
        return "", None, None
    if protocol == ANTHROPIC:
        kind = data.get("type")
        if kind == "content_block_delta":
            delta = data.get("delta") or {}
            if isinstance(delta, dict) and delta.get("type") == "text_delta":
                return str(delta.get("text") or ""), None, None
            return "", None, None
        if kind == "message_delta":
            delta = data.get("delta") or {}
            reason = delta.get("stop_reason") if isinstance(delta, dict) else None
            return "", str(reason) if reason else None, None
        if kind == "message_start":
            message = data.get("message") or {}
            model = message.get("model") if isinstance(message, dict) else None
            return "", None, str(model) if model else None
        return "", None, None
    choices = data.get("choices") or []
    choice = choices[0] if choices and isinstance(choices[0], dict) else {}
    delta = choice.get("delta") or {}
    text = str(delta.get("content") or "") if isinstance(delta, dict) else ""
    finish = choice.get("finish_reason")
    model = data.get("model")
    return text, str(finish) if finish else None, str(model) if model else None


def parse_chat_text(protocol: str, data: dict, *, allow_reasoning: bool = False) -> str:
    if protocol == ANTHROPIC:
        blocks = data.get("content") or []
        texts = [str(block.get("text") or "") for block in blocks
                 if isinstance(block, dict) and block.get("type") in (None, "text")]
        return "".join(texts).strip()
    choices = data.get("choices") or []
    message = (choices[0].get("message") or {}) if choices else {}
    content = (message.get("content") or "").strip()
    if content:
        return content
    # 探测时允许把推理内容当作“有响应”；问数时不接受，避免把思维链当 SQL
    return (message.get("reasoning_content") or "").strip() if allow_reasoning else ""


def reply_diagnostics(protocol: str, data: dict) -> dict:
    """Wire-level facts about one upstream reply, safe to persist in a run trace.

    只记录计数、标志与上游的结束原因，**不含**提示词、答案或思维链文本。之所以需要它：
    ``MODEL_EMPTY_RESPONSE`` 与「解析不出 JSON」在 trace 里长得一样，但「被 max_tokens
    截断」和「正文为空、内容都在 reasoning_content」的处置方式完全不同——没有结束原因和
    这两个长度，事后再看只能猜。
    """
    if protocol == ANTHROPIC:
        blocks = data.get("content") or []
        usage = data.get("usage") or {}
        diag = {"stop_reason": data.get("stop_reason"),
                "input_tokens": usage.get("input_tokens"),
                "output_tokens": usage.get("output_tokens"),
                "content_chars": sum(len(str(block.get("text") or "")) for block in blocks
                                     if isinstance(block, dict)),
                "reasoning_chars": 0}
    else:
        choices = data.get("choices") or []
        choice = choices[0] if choices and isinstance(choices[0], dict) else {}
        message = choice.get("message") or {}
        usage = data.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        diag = {"finish_reason": choice.get("finish_reason"),
                "prompt_tokens": usage.get("prompt_tokens"),
                "completion_tokens": usage.get("completion_tokens"),
                "reasoning_tokens": details.get("reasoning_tokens"),
                "content_chars": len(message.get("content") or ""),
                "reasoning_chars": len(message.get("reasoning_content") or "")}
    diag["truncated"] = diag.get("finish_reason") == "length" or diag.get("stop_reason") == "max_tokens"
    diag["model"] = data.get("model")
    return diag


def model_error(reply: dict, fallback: str = "MODEL_UNAVAILABLE") -> RuntimeError:
    """A failed reply as a ``RuntimeError`` that still carries its diagnostics.

    ``rag_engine`` / ``sql_engine`` 把这个错误码一路抛到 run trace；在这里把线上事实附上，
    才能让一次 ``MODEL_EMPTY_RESPONSE`` 从死胡同变成可诊断事件。
    """
    exc = RuntimeError(reply.get("error_code") or fallback)
    if reply.get("diagnostics"):
        exc.diagnostics = reply["diagnostics"]
    return exc


def with_reply_diagnostics(exc: Exception, reply: dict) -> Exception:
    """Attach a reply's diagnostics to a parse error raised from that same reply."""
    if reply.get("diagnostics"):
        exc.diagnostics = reply["diagnostics"]
    return exc


def diagnostics_of(exc: BaseException) -> dict:
    """``{"diagnostics": {...}}`` for one attempt record, ``{}`` when unavailable."""
    diagnostics = getattr(exc, "diagnostics", None)
    return {"diagnostics": diagnostics} if diagnostics else {}


def parse_models(data: dict) -> list[str]:
    return sorted(str(item.get("id")) for item in (data.get("data") or [])
                  if isinstance(item, dict) and item.get("id"))


def upstream_message(body: str) -> str:
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return (body or "")[:300]
    if isinstance(data, dict):
        error = data.get("error")
        if isinstance(error, dict) and error.get("message"):
            return str(error["message"])[:300]
        if isinstance(error, str) and error:
            return error[:300]
        for field in ("message", "msg", "detail"):
            if data.get(field):
                return str(data[field])[:300]
    return (body or "")[:300]


def classify_status(status: int, body: str = "") -> tuple[str, str]:
    """Map an upstream HTTP status to a stable error code the UI can explain."""
    message = upstream_message(body)
    lowered = message.lower()
    if status == 401:
        return "MODEL_AUTH_FAILED", message or "上游拒绝该密钥（401）"
    if status == 402 or any(hint in lowered for hint in BALANCE_HINTS):
        return "MODEL_BALANCE_EMPTY", message or "上游账户额度不足"
    if status == 403:
        return "MODEL_AUTH_FAILED", message or "上游拒绝访问（403）"
    if status == 404:
        return "MODEL_NOT_FOUND", message or "接口或模型不存在（404）"
    if status in (408, 504):
        return "MODEL_TIMEOUT", message or "上游超时"
    if status == 429:
        return "MODEL_RATE_LIMITED", message or "上游限流（429）"
    return "MODEL_UPSTREAM_ERROR", message or f"上游返回 HTTP {status}"


def _transport_error(exc: Exception) -> tuple[str, str]:
    if isinstance(exc, httpx.TimeoutException):
        return "MODEL_TIMEOUT", "调用模型服务超时"
    if isinstance(exc, httpx.ConnectError):
        return "MODEL_UNREACHABLE", f"无法连接模型服务：{exc}"
    return "MODEL_UNREACHABLE", f"模型服务请求失败：{exc}"


def is_local(url: str) -> bool:
    host = (httpx.URL(url).host or "").lower()
    return host in LOCAL_HOSTS or host.endswith(".local")


def make_client(url: str, profile: dict, timeout: float) -> httpx.Client:
    """httpx 会经 urllib 读取系统代理（macOS 上包括"忽略列表"以外的全局代理）。

    本机地址必须直连，否则 localhost 网关会被塞进系统代理导致挂起或 502；
    远端地址仍尊重系统/环境代理，也可以用 profile 里的 proxy 显式指定。

    环境代理**对 httpx 不可用**时退化为直连（见下方 except）：例如
    `ALL_PROXY=socks5://…` 而 venv 未安装 `socksio`，或 `NO_PROXY` 里写成带方括号的
    `[::1]`（httpx 会把它拼成 `all://*[::1]`，netloc 被误拆出端口 `1]`）。这两种情况
    都在 `httpx.Client(...)` 构造挂载表时就抛错，而**不是**等到选中该代理才失败，
    因此不兜底会让每一次远端模型调用都整体 500——哪怕目标域名本来就在 NO_PROXY 的
    直连列表里（`api.deepseek.com` 就是如此）。
    """
    limits = httpx.Timeout(timeout, connect=min(CONNECT_TIMEOUT, timeout))
    # The direct-to-local rule wins over every proxy source, including one configured
    # explicitly in the profile: routing the localhost gateway through a relay is exactly
    # the hang/502 this function exists to prevent.
    if is_local(url):
        return httpx.Client(timeout=limits, follow_redirects=True, trust_env=False)
    proxy = (profile.get("proxy") or "").strip()
    if proxy:
        return httpx.Client(timeout=limits, follow_redirects=True, proxy=proxy, trust_env=False)
    try:
        return httpx.Client(timeout=limits, follow_redirects=True)
    except (ImportError, httpx.InvalidURL) as exc:
        logging.warning("环境代理不可用，本次请求改直连：%s", exc)
        return httpx.Client(timeout=limits, follow_redirects=True, trust_env=False)


def _request(profile: dict, resource: str, *, payload: dict | None = None,
             timeout: float | None = None) -> tuple[dict | None, tuple[str, str] | None]:
    base_url = normalize_base_url(profile.get("base_url"))
    if not base_url:
        return None, ("MODEL_BASE_URL_MISSING", "请填写接口地址")
    if not (profile.get("api_key") or "").strip():
        return None, ("MODEL_KEY_MISSING", "请填写 API 密钥")
    url = endpoint(base_url, profile.get("protocol") or OPENAI, resource)
    limit = timeout or float(profile.get("timeout_s") or (DEFAULT_TIMEOUT if resource == "chat" else MODEL_LIST_TIMEOUT))
    try:
        with make_client(url, profile, limit) as client:
            response = client.request("POST" if payload is not None else "GET", url,
                                      headers=headers_for(profile), json=payload)
    except httpx.HTTPError as exc:
        return None, _transport_error(exc)
    if response.status_code >= 400:
        return None, classify_status(response.status_code, response.text)
    try:
        return response.json(), None
    except (json.JSONDecodeError, ValueError):
        return None, ("MODEL_INVALID_RESPONSE", "上游未返回 JSON")


def list_models(profile: dict, *, timeout: float | None = None) -> dict:
    data, error = _request(profile, "models", timeout=timeout)
    if error:
        code, message = error
        return {"ok": False, "error_code": code, "message": message}
    return {"ok": True, "models": parse_models(data or {}), "protocol": profile.get("protocol") or OPENAI}


def _reasoning_truncated_empty(diagnostics: dict, text: str) -> bool:
    """True when a reasoning model exhausted max_tokens while thinking and emitted zero content."""
    return (
        not text
        and bool(diagnostics.get("truncated"))
        and (int(diagnostics.get("reasoning_chars") or 0) > 0
             or int(diagnostics.get("reasoning_tokens") or 0) > 0)
    )


def _expanded_retry_profile(profile: dict, max_tokens: int | None) -> tuple[dict, int | None]:
    """Build an expanded token budget for a single reasoning-truncation retry."""
    protocol = profile.get("protocol") or OPENAI
    if protocol == ANTHROPIC:
        current = _effective_max_tokens(profile, max_tokens) or DEFAULT_MAX_TOKENS
        bumped = min(max(current * 3, 8192), 32768)
        return {**profile, "max_tokens": bumped}, bumped
    # OpenAI-compatible: omit max_tokens (0 = unlimited) so reasoning models can finish content.
    return {**profile, "max_tokens": 0}, None


def chat(profile: dict, system: str | None, user: str, *, timeout: float | None = None,
         max_tokens: int | None = None, allow_reasoning: bool = False,
         temperature: float | None = None, _hard_max_tokens: bool = False,
         _allow_budget_retry: bool = True) -> dict:
    if not (profile.get("model") or "").strip():
        return {"ok": False, "error_code": "MODEL_NAME_MISSING", "message": "请填写模型名称"}
    payload = build_chat_payload(profile, system, user, max_tokens=max_tokens,
                                 temperature=temperature, hard_max_tokens=_hard_max_tokens)
    started = time.monotonic()
    data, error = _request(profile, "chat", payload=payload, timeout=timeout)
    elapsed = round((time.monotonic() - started) * 1000, 1)
    if error:
        code, message = error
        return {"ok": False, "error_code": code, "message": message, "elapsed_ms": elapsed,
                "model": profile.get("model"), "protocol": profile.get("protocol") or OPENAI}
    protocol = profile.get("protocol") or OPENAI
    data = data or {}
    diagnostics = reply_diagnostics(protocol, data)
    if diagnostics["truncated"]:
        logging.warning("上游响应被截断：finish=%s completion_tokens=%s",
                        diagnostics.get("finish_reason") or diagnostics.get("stop_reason"),
                        diagnostics.get("completion_tokens") or diagnostics.get("output_tokens"))
    text = parse_chat_text(protocol, data, allow_reasoning=allow_reasoning)
    if _allow_budget_retry and not _hard_max_tokens and _reasoning_truncated_empty(diagnostics, text):
        # Reasoning models can spend the entire max_tokens budget on internal reasoning before
        # writing visible content; retry once with an expanded/unlimited budget.
        retry_profile, retry_max = _expanded_retry_profile(profile, max_tokens)
        if retry_profile.get("max_tokens") != profile.get("max_tokens") or "max_tokens" in payload:
            logging.warning("推理模型在 max_tokens=%s 内耗尽思考预算且正文为空，自动放宽输出上限重试一次",
                            payload.get("max_tokens"))
            retried = chat(retry_profile, system, user, timeout=timeout, max_tokens=retry_max,
                           allow_reasoning=allow_reasoning, temperature=temperature,
                           _hard_max_tokens=False, _allow_budget_retry=False)
            if retried.get("elapsed_ms") is not None:
                retried["elapsed_ms"] = round(elapsed + float(retried["elapsed_ms"]), 1)
            return retried
    if not text:
        logging.warning("上游未返回可用正文：%s", diagnostics)
        return {"ok": False, "error_code": "MODEL_EMPTY_RESPONSE", "message": "上游返回了空内容",
                "elapsed_ms": elapsed, "model": profile.get("model"), "protocol": protocol,
                "diagnostics": diagnostics}
    return {"ok": True, "text": text, "model": data.get("model") or profile.get("model"),
            "elapsed_ms": elapsed, "protocol": protocol, "diagnostics": diagnostics}


def _stream_reasoning_chars(protocol: str, data: dict) -> int:
    if not isinstance(data, dict) or protocol == ANTHROPIC:
        return 0
    choices = data.get("choices") or []
    choice = choices[0] if choices and isinstance(choices[0], dict) else {}
    delta = choice.get("delta") or {}
    if isinstance(delta, dict) and delta.get("reasoning_content"):
        return len(str(delta.get("reasoning_content") or ""))
    return 0


def chat_stream(profile: dict, system: str | None, user: str, *, on_delta=None,
                timeout: float | None = None, max_tokens: int | None = None,
                temperature: float | None = None, _allow_budget_retry: bool = True) -> dict:
    """Streaming chat over OpenAI-compatible or Anthropic SSE, returning the same envelope as ``chat``.

    When ``on_delta`` is ``None`` this delegates directly to :func:`chat`. If an upstream proxy
    returns a single JSON body despite ``stream=True``, it is decoded cleanly as a non-streaming reply.
    """
    if on_delta is None:
        return chat(profile, system, user, timeout=timeout, max_tokens=max_tokens, temperature=temperature)
    if not (profile.get("model") or "").strip():
        return {"ok": False, "error_code": "MODEL_NAME_MISSING", "message": "请填写模型名称"}
    base_url = normalize_base_url(profile.get("base_url"))
    if not base_url:
        return {"ok": False, "error_code": "MODEL_BASE_URL_MISSING", "message": "请填写接口地址"}
    if not (profile.get("api_key") or "").strip():
        return {"ok": False, "error_code": "MODEL_KEY_MISSING", "message": "请填写 API 密钥"}
    protocol = profile.get("protocol") or OPENAI
    url = endpoint(base_url, protocol, "chat")
    limit = timeout or float(profile.get("timeout_s") or DEFAULT_TIMEOUT)
    payload = build_chat_payload(profile, system, user, max_tokens=max_tokens,
                                 temperature=temperature, stream=True)
    headers = {**headers_for(profile), "Accept": "text/event-stream"}
    started = time.monotonic()
    chunks: list[str] = []
    reasoning_chars = 0
    finish_reason: str | None = None
    model_name: str | None = None
    try:
        with make_client(url, profile, limit) as client:
            with client.stream("POST", url, headers=headers, json=payload) as response:
                if response.status_code >= 400:
                    body = response.read().decode("utf-8", errors="replace")
                    code, message = classify_status(response.status_code, body)
                    return {"ok": False, "error_code": code, "message": message,
                            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                            "model": profile.get("model"), "protocol": protocol}
                content_type = (response.headers.get("content-type") or "").lower()
                if "application/json" in content_type and "text/event-stream" not in content_type:
                    raw = response.read().decode("utf-8", errors="replace")
                    try:
                        data = json.loads(raw)
                    except (json.JSONDecodeError, ValueError):
                        return {"ok": False, "error_code": "MODEL_INVALID_RESPONSE", "message": "上游未返回 JSON",
                                "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                                "model": profile.get("model"), "protocol": protocol}
                    text = parse_chat_text(protocol, data or {})
                    diagnostics = reply_diagnostics(protocol, data or {})
                    if not text:
                        return {"ok": False, "error_code": "MODEL_EMPTY_RESPONSE", "message": "上游返回了空内容",
                                "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                                "model": profile.get("model"), "protocol": protocol,
                                "diagnostics": diagnostics}
                    try:
                        on_delta(text)
                    except Exception:
                        logging.exception("Stream delta callback failed")
                    return {"ok": True, "text": text, "model": (data or {}).get("model") or profile.get("model"),
                            "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                            "protocol": protocol, "diagnostics": diagnostics}
                for line in response.iter_lines():
                    if not line:
                        continue
                    stripped = line.strip()
                    if not stripped.startswith("data:"):
                        continue
                    data_str = stripped[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        event_data = json.loads(data_str)
                    except (json.JSONDecodeError, ValueError):
                        continue
                    reasoning_chars += _stream_reasoning_chars(protocol, event_data)
                    piece, finish, model = parse_stream_delta(protocol, event_data)
                    if model:
                        model_name = model
                    if finish:
                        finish_reason = finish
                    if piece:
                        chunks.append(piece)
                        try:
                            on_delta(piece)
                        except Exception:
                            logging.exception("Stream delta callback failed")
    except httpx.HTTPError as exc:
        code, message = _transport_error(exc)
        return {"ok": False, "error_code": code, "message": message,
                "elapsed_ms": round((time.monotonic() - started) * 1000, 1),
                "model": profile.get("model"), "protocol": protocol}
    elapsed = round((time.monotonic() - started) * 1000, 1)
    text = "".join(chunks).strip()
    diagnostics = {
        "finish_reason" if protocol != ANTHROPIC else "stop_reason": finish_reason,
        "content_chars": len(text),
        "reasoning_chars": reasoning_chars,
        "truncated": finish_reason in {"length", "max_tokens"},
        "model": model_name or profile.get("model"),
        "streamed": True,
    }
    if _allow_budget_retry and _reasoning_truncated_empty(diagnostics, text):
        retry_profile, retry_max = _expanded_retry_profile(profile, max_tokens)
        if retry_profile.get("max_tokens") != profile.get("max_tokens") or "max_tokens" in payload:
            logging.warning("流式推理模型在 max_tokens=%s 内耗尽思考预算且正文为空，自动放宽输出上限重试一次",
                            payload.get("max_tokens"))
            retried = chat_stream(retry_profile, system, user, on_delta=on_delta, timeout=timeout,
                                  max_tokens=retry_max, temperature=temperature, _allow_budget_retry=False)
            if retried.get("elapsed_ms") is not None:
                retried["elapsed_ms"] = round(elapsed + float(retried["elapsed_ms"]), 1)
            return retried
    if not text:
        return {"ok": False, "error_code": "MODEL_EMPTY_RESPONSE", "message": "上游返回了空内容",
                "elapsed_ms": elapsed, "model": profile.get("model"), "protocol": protocol,
                "diagnostics": diagnostics}
    return {"ok": True, "text": text, "model": model_name or profile.get("model"),
            "elapsed_ms": elapsed, "protocol": protocol, "diagnostics": diagnostics}


def test_chat(profile: dict, *, timeout: float | None = None) -> dict:
    """Minimal real conversation to prove the profile works end to end."""
    result = chat(profile, None, "只回复两个字：可用", timeout=timeout, max_tokens=64,
                  allow_reasoning=True, _hard_max_tokens=True, _allow_budget_retry=False)
    if result.get("ok"):
        result["reply"] = result.pop("text")[:120]
    return result
