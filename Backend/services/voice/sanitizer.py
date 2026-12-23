from __future__ import annotations

import re
from typing import Any, Dict

_REDACTED = "[REDACTED]"
_REDACTED_PII = "[REDACTED_PII]"

_SENSITIVE_KEY_EXACT = frozenset(
    {
        "api_key",
        "apikey",
        "x-api-key",
        "x_api_key",
        "api-subscription-key",
        "authorization",
        "access_token",
        "refresh_token",
        "signing_secret",
        "webhook_secret",
        "client_secret",
        "secret",
        "secret_key",
        "password",
        "private_key",
        "credentials",
        "credential",
        "auth_token",
        "bearer_token",
    }
)

_SENSITIVE_KEY_SUBSTRINGS = (
    "api_key",
    "apikey",
    "secret",
    "password",
    "private_key",
    "access_token",
    "refresh_token",
    "signing_key",
    "credential",
)

_SAFE_TOKEN_KEYS = frozenset(
    {
        "max_tokens",
        "token_limit",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "tts_config",
        "voice_config",
        "language_config",
    }
)

_PII_NORMALIZED_KEYS = frozenset(
    {
        "useridentifier",
        "userphonenumber",
        "agentphonenumber",
        "phonenumber",
        "phonenumbers",
        "phone",
        "mobile",
        "mobilenumber",
        "telephone",
        "contact",
        "contactnumber",
        "email",
        "emailaddress",
    }
)

_PHONE_NORMALIZED_KEYS = frozenset(
    {
        "userphonenumber",
        "agentphonenumber",
        "phonenumber",
        "phonenumbers",
        "phone",
        "mobile",
        "mobilenumber",
        "telephone",
        "contactnumber",
    }
)

_SAFE_ID_KEYS = frozenset(
    {
        "id",
        "interactionid",
        "attemptid",
        "cohortid",
        "campaignid",
        "deploymentid",
        "appid",
        "providereventid",
        "requestid",
        "executionid",
    }
)

_SECRET_VALUE_RE = re.compile(
    r"(?:^Bearer\s+\S+|^sk-[A-Za-z0-9_-]{16,}|^AIza[0-9A-Za-z_-]{20,}|^whsec_[A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
_EMAIL_INLINE_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_INLINE_RE = re.compile(
    r"(?:\+\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?)?\d{3,5}[-.\s]?\d{4,5}\b"
)


def _normalize_key(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.strip().lower())


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    if lowered in _SAFE_TOKEN_KEYS:
        return False
    if lowered in _SENSITIVE_KEY_EXACT:
        return True
    if any(sub in lowered for sub in _SENSITIVE_KEY_SUBSTRINGS):
        return True
    if lowered == "authorization":
        return True
    return False


def mask_phone_number(phone: str) -> str:
    cleaned = (phone or "").strip()
    if len(cleaned) <= 4:
        return "****"
    return f"{'*' * (len(cleaned) - 4)}{cleaned[-4:]}"


def scrub_pii_text(text: str) -> str:
    """Redact inline email addresses and phone numbers from free-form text/transcripts."""
    scrubbed = _EMAIL_INLINE_RE.sub("[REDACTED_EMAIL]", text)
    scrubbed = _PHONE_INLINE_RE.sub("[REDACTED_PHONE]", scrubbed)
    return scrubbed


def sanitize_provider_payload(value: Any, *, _depth: int = 0) -> Any:
    """Recursively redact secrets, tokens, passwords, and raw phone numbers from provider payloads."""
    if _depth > 20:
        return "[TRUNCATED]"

    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = _REDACTED
            elif _normalize_key(key_str) in _PHONE_NORMALIZED_KEYS:
                if v is None:
                    sanitized[key_str] = None
                elif isinstance(v, list):
                    sanitized[key_str] = [mask_phone_number(str(item)) for item in v]
                elif isinstance(v, str):
                    sanitized[key_str] = mask_phone_number(v)
                else:
                    sanitized[key_str] = _REDACTED
            else:
                sanitized[key_str] = sanitize_provider_payload(v, _depth=_depth + 1)
        return sanitized

    if isinstance(value, list):
        return [sanitize_provider_payload(item, _depth=_depth + 1) for item in value]

    if isinstance(value, str) and _SECRET_VALUE_RE.match(value.strip()):
        return _REDACTED

    return value


def sanitize_webhook_payload(value: Any, *, _depth: int = 0) -> Any:
    """Strictly sanitize Sarvam webhook payloads before persistence (PII + secrets + transcripts)."""
    if _depth > 20:
        return "[TRUNCATED]"

    if value is None:
        return None

    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for k, v in value.items():
            key_str = str(k)
            norm = _normalize_key(key_str)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = _REDACTED
            elif norm in _SAFE_ID_KEYS:
                sanitized[key_str] = v
            elif norm in _PII_NORMALIZED_KEYS:
                if v is None:
                    sanitized[key_str] = None
                elif norm in _PHONE_NORMALIZED_KEYS and isinstance(v, list):
                    sanitized[key_str] = [mask_phone_number(str(item)) for item in v]
                elif norm in _PHONE_NORMALIZED_KEYS and isinstance(v, str):
                    sanitized[key_str] = mask_phone_number(v)
                else:
                    sanitized[key_str] = _REDACTED_PII
            else:
                sanitized[key_str] = sanitize_webhook_payload(v, _depth=_depth + 1)
        return sanitized

    if isinstance(value, list):
        return [sanitize_webhook_payload(item, _depth=_depth + 1) for item in value]

    if isinstance(value, str):
        stripped = value.strip()
        if _SECRET_VALUE_RE.match(stripped):
            return _REDACTED
        return scrub_pii_text(value)

    return value
