"""LLM configuration helpers.

API keys are stored encrypted at rest in ``generation_settings.llm_api_key``
using a key derived from the app's ``SECRET_KEY``. Nothing here talks to a
network; the provider client lives in :mod:`llm_provider`.
"""
from __future__ import annotations

import base64
import hashlib
import hmac

try:
    from cryptography.fernet import Fernet, InvalidToken
except ImportError:  # pragma: no cover - surfaced as a clear runtime error
    Fernet = None
    InvalidToken = Exception

_ENCRYPTED_PREFIX = "enc:v1:"
_SECRET = None


def configure(secret):
    """Set the process-wide secret used by engine calls (set by the Flask app)."""
    global _SECRET
    _SECRET = secret


def get_secret():
    import os
    return _SECRET or os.environ.get("CONTENT_SECRET_KEY") or "contentcreation-dev"

PROVIDER_DEFAULTS = {
    "openai": "https://api.openai.com/v1",
    "anthropic": "https://api.anthropic.com/v1",
    "google": "https://generativelanguage.googleapis.com/v1beta",
    "opencode-go": "https://opencode.ai/inference/go/openai/v1",
    "opencode": "https://opencode.ai/inference/v1",
    "deepseek": "https://api.deepseek.com/v1",
    "ollama": "http://localhost:11434/v1",
    "lmstudio": "http://localhost:1234/v1",
}

PROVIDER_SHAPES = {
    "openai": "openai",
    "opencode-go": "openai",
    "opencode": "openai",
    "deepseek": "openai",
    "ollama": "openai",
    "lmstudio": "openai",
    "anthropic": "anthropic",
    "google": "google",
}


def _fernet(secret):
    if Fernet is None:
        raise RuntimeError(
            "cryptography is required to store LLM API keys securely; "
            "install it with 'pip install cryptography'."
        )
    digest = hashlib.sha256((secret or "contentcreation-dev").encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_api_key(secret, value):
    """Encrypt a raw API key. Empty values stay empty."""
    if not value:
        return ""
    token = _fernet(secret).encrypt(value.encode("utf-8")).decode("utf-8")
    return _ENCRYPTED_PREFIX + token


def decrypt_api_key(secret, stored):
    """Decrypt a stored API key. Returns "" for missing/legacy plaintext."""
    if not stored:
        return ""
    if not stored.startswith(_ENCRYPTED_PREFIX):
        # Legacy plaintext value (should not happen) - treat as unusable.
        return ""
    token = stored[len(_ENCRYPTED_PREFIX):]
    try:
        return _fernet(secret).decrypt(token.encode("utf-8")).decode("utf-8")
    except (InvalidToken, ValueError):
        return ""


def mask_api_key(raw):
    """Show only the last four characters of a key."""
    if not raw:
        return ""
    tail = raw[-4:] if len(raw) >= 4 else raw
    return "\u2022" * 8 + tail


def provider_shape(provider):
    return PROVIDER_SHAPES.get((provider or "").strip().lower(), "openai")


def default_base_url(provider):
    return PROVIDER_DEFAULTS.get((provider or "").strip().lower(), "")


def load_llm_settings(db, org_id, secret=None):
    """Return the raw row plus decrypted key and provider shape."""
    secret = secret or get_secret()
    row = db.execute(
        "SELECT * FROM generation_settings WHERE org_id = ?", (org_id,)
    ).fetchone()
    defaults = {
        "llm_enabled": 0,
        "llm_provider": "openai",
        "llm_base_url": "",
        "llm_model": "",
        "llm_api_key": "",
        "llm_temperature": 0.7,
        "llm_max_tokens": 1200,
        "llm_use_content": 1,
        "llm_use_ideas": 1,
        "llm_use_intelligence": 1,
        "llm_intel_daily_cap": 20,
        "llm_last_check_at": "",
        "llm_last_check_status": "",
    }
    if row is not None:
        defaults.update({k: row[k] for k in defaults if k in row.keys()})
    api_key = decrypt_api_key(secret, defaults.get("llm_api_key") or "")
    return {
        "org_id": org_id,
        "enabled": bool(int(defaults.get("llm_enabled") or 0)),
        "provider": (defaults.get("llm_provider") or "openai").strip().lower(),
        "base_url": (defaults.get("llm_base_url") or "").strip()
        or default_base_url(defaults.get("llm_provider")),
        "model": (defaults.get("llm_model") or "").strip(),
        "api_key": api_key,
        "api_key_stored": bool(defaults.get("llm_api_key")),
        "temperature": float(defaults.get("llm_temperature") or 0.7),
        "max_tokens": int(defaults.get("llm_max_tokens") or 1200),
        "use_content": bool(int(defaults.get("llm_use_content") or 0)),
        "use_ideas": bool(int(defaults.get("llm_use_ideas") or 0)),
        "use_intelligence": bool(int(defaults.get("llm_use_intelligence") or 0)),
        "intel_daily_cap": int(defaults.get("llm_intel_daily_cap") or 20),
        "last_check_at": defaults.get("llm_last_check_at") or "",
        "last_check_status": defaults.get("llm_last_check_status") or "",
        "shape": provider_shape(defaults.get("llm_provider")),
    }


def is_ready(settings):
    """A provider connection is usable when enabled with a model configured."""
    if not settings.get("enabled") or not settings.get("model"):
        return False
    # Local servers may not need a key.
    if (settings.get("provider") or "") in {"ollama", "lmstudio"}:
        return True
    return bool(settings.get("api_key"))


def usage_today(db, org_id, feature):
    row = db.execute(
        "SELECT COUNT(*) AS c FROM llm_usage_log "
        "WHERE org_id = ? AND feature = ? AND substr(created_at, 1, 10) = date('now')",
        (org_id, feature),
    ).fetchone()
    return int(row["c"] if row else 0)


def record_usage(db, org_id, feature, model, tokens_in=0, tokens_out=0,
                 cost_estimate=0.0, status="ok"):
    db.execute(
        "INSERT INTO llm_usage_log "
        "(org_id, feature, model, tokens_in, tokens_out, cost_estimate, status) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (org_id, feature, model or "", int(tokens_in or 0), int(tokens_out or 0),
         float(cost_estimate or 0), status),
    )


def constant_time_equal(a, b):
    return hmac.compare_digest(a or "", b or "")
