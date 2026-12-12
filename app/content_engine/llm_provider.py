"""Minimal multi-provider LLM client.

Supports three request shapes (OpenAI-compatible, Anthropic, Google Gemini)
so the same configuration block can drive hosted or local models. All
network failures raise :class:`LLMError`; callers are expected to fall back
to the deterministic engine.
"""
from __future__ import annotations

import json
import re
import secrets
from urllib.parse import urlparse

import requests

from .llm_config import provider_shape

USER_AGENT = "contentcreation/1.0"
_SESSION_ID = secrets.token_hex(16)
DEFAULT_TIMEOUT = 90


class LLMError(Exception):
    """Raised for any provider/network/parsing failure."""


class LLMResult:
    def __init__(self, text="", data=None, model="", tokens_in=0, tokens_out=0):
        self.text = text
        self.data = data
        self.model = model
        self.tokens_in = tokens_in
        self.tokens_out = tokens_out


def _endpoint(shape, base_url, model):
    base = (base_url or "").rstrip("/")
    if not base:
        raise LLMError("LLM base URL is not configured")
    if shape == "anthropic":
        if base.endswith("/messages"):
            return base
        return base + "/messages"
    if shape == "google":
        return base + "/models/" + model + ":generateContent"
    if base.endswith("/chat/completions"):
        return base
    return base + "/chat/completions"


def _headers(settings, shape):
    provider = (settings.get("provider") or "").lower()
    api_key = settings.get("api_key") or ""
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    host = urlparse(settings.get("base_url") or "").hostname or ""
    is_opencode = host == "opencode.ai" or host.endswith(".opencode.ai")
    if shape == "anthropic":
        if api_key:
            headers["x-api-key"] = api_key
        headers["anthropic-version"] = "2023-06-01"
    elif shape == "google":
        if api_key:
            headers["x-goog-api-key"] = api_key
    else:
        if api_key:
            headers["Authorization"] = "Bearer " + api_key
        if is_opencode:
            headers["x-opencode-session"] = _SESSION_ID
    return headers


def _payload(shape, settings, system, user, json_mode, temperature, max_tokens):
    temp = float(temperature if temperature is not None else settings.get("temperature", 0.7))
    tokens = int(max_tokens or settings.get("max_tokens") or 1200)
    if shape == "anthropic":
        body = {
            "model": settings.get("model"),
            "max_tokens": tokens,
            "temperature": temp,
            "system": system or "",
            "messages": [{"role": "user", "content": user}],
        }
        return body
    if shape == "google":
        body = {
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"temperature": temp, "maxOutputTokens": tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        return body
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": user})
    return {
        "model": settings.get("model"),
        "messages": messages,
        "temperature": temp,
        "max_tokens": tokens,
    }


def _extract_text_and_usage(shape, payload):
    tokens_in = tokens_out = 0
    if shape == "anthropic":
        blocks = payload.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        usage = payload.get("usage") or {}
        tokens_in = int(usage.get("input_tokens") or 0)
        tokens_out = int(usage.get("output_tokens") or 0)
    elif shape == "google":
        candidates = payload.get("candidates") or []
        parts = []
        if candidates:
            for part in (candidates[0].get("content") or {}).get("parts", []) or []:
                parts.append(part.get("text", ""))
        text = "".join(parts)
        usage = payload.get("usageMetadata") or {}
        tokens_in = int(usage.get("promptTokenCount") or 0)
        tokens_out = int(usage.get("candidatesTokenCount") or 0)
    else:
        choices = payload.get("choices") or []
        if not choices:
            raise LLMError("Provider returned no choices")
        message = choices[0].get("message") or {}
        text = message.get("content") or ""
        if isinstance(text, list):
            text = "".join(p.get("text", "") for p in text if isinstance(p, dict))
        usage = payload.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)
    return text, tokens_in, tokens_out


def extract_json(text):
    """Best-effort JSON extraction from a model response."""
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except (ValueError, TypeError):
        pass
    start_positions = [p for p in (cleaned.find("{"), cleaned.find("[")) if p != -1]
    if not start_positions:
        return None
    start = min(start_positions)
    end = max(cleaned.rfind("}"), cleaned.rfind("]"))
    if end <= start:
        return None
    try:
        return json.loads(cleaned[start:end + 1])
    except (ValueError, TypeError):
        return None


def complete(settings, system, user, json_mode=False, temperature=None,
             max_tokens=None, timeout=DEFAULT_TIMEOUT):
    """Send one completion request and return an :class:`LLMResult`."""
    if not settings.get("model"):
        raise LLMError("LLM model is not configured")
    shape = provider_shape(settings.get("provider"))
    url = _endpoint(shape, settings.get("base_url"), settings.get("model"))
    body = _payload(shape, settings, system, user, json_mode, temperature, max_tokens)
    try:
        response = requests.post(
            url, headers=_headers(settings, shape), json=body, timeout=timeout
        )
    except requests.RequestException as exc:
        raise LLMError("LLM request failed: %s" % exc) from exc
    if response.status_code >= 400:
        detail = (response.text or "").strip()[:400]
        raise LLMError("LLM provider returned HTTP %s: %s" % (response.status_code, detail))
    try:
        payload = response.json()
    except ValueError as exc:
        raise LLMError("LLM provider returned invalid JSON") from exc
    text, tokens_in, tokens_out = _extract_text_and_usage(shape, payload)
    data = extract_json(text) if json_mode else None
    return LLMResult(
        text=text,
        data=data,
        model=settings.get("model") or "",
        tokens_in=tokens_in,
        tokens_out=tokens_out,
    )


def test_connection(settings):
    """Cheap round-trip used by the settings screen.

    A parsed 2xx response proves the endpoint, credentials and model are valid.
    Some reasoning-capable models occasionally return an empty text body when
    their token budget is exhausted, so the presence of a completion (not the
    text itself) is what matters here.
    """
    return complete(
        settings,
        "You are a connectivity check. Reply with exactly the word OK.",
        "Reply with exactly: OK",
        json_mode=False,
        max_tokens=32,
        timeout=30,
    )


def complete_json(settings, system, user, fallback=None, max_tokens=None):
    """Return parsed JSON, or ``fallback`` when the model does not comply."""
    result = complete(settings, system, user, json_mode=True, max_tokens=max_tokens)
    if result.data is None:
        return fallback, result
    return result.data, result
