"""Mobile update gate.

Old mobile builds keep sending X-User-ID / X-Company-ID and cannot be changed from the server, so once strict
identity is on they would just fail. The gate answers them with a clear "update required" instead.

Off unless MIN_MOBILE_VERSION is set (e.g. 1.5.0). When set, a request with X-Platform containing "mobile" is
refused with HTTP 426 {"code": "UPGRADE_REQUIRED", ...} when its X-Client-Version (sent by builds that
carry the new auth) is missing or lower than the minimum. Web, workers and non-mobile calls are never gated.
MOBILE_STORE_URL overrides the store link (default: the Google Play listing for com.workfloww.lucidmobile).
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Mapping, Optional, Tuple

DEFAULT_STORE_URL = "https://play.google.com/store/apps/details?id=com.workfloww.lucidmobile"
_EXEMPT_PATHS = ("/", "/health", "/docs", "/openapi.json", "/redoc")


def _store_url() -> str:
    """MOBILE_STORE_URL when it is a real http(s) link, else the default (a bare package id is not a link)."""
    configured = (os.getenv("MOBILE_STORE_URL") or "").strip()
    return configured if configured.lower().startswith(("https://", "http://")) else DEFAULT_STORE_URL


def parse_version(value: Optional[str]) -> Optional[Tuple[int, ...]]:
    """'1.5.0' -> (1, 5, 0); tolerates a leading v and a suffix like 1.5.0-beta. None when unparseable."""
    if not value:
        return None
    match = re.match(r"^\s*v?(\d+(?:\.\d+){0,3})", str(value))
    if not match:
        return None
    return tuple(int(part) for part in match.group(1).split("."))


def _pad(version: Tuple[int, ...], size: int = 4) -> Tuple[int, ...]:
    return version + (0,) * (size - len(version))


def mobile_upgrade_required(headers: Mapping[str, str], path: str) -> Optional[Dict[str, Any]]:
    minimum_raw = os.getenv("MIN_MOBILE_VERSION", "").strip()
    if not minimum_raw:
        return None
    minimum = parse_version(minimum_raw)
    if minimum is None:
        return None  # a malformed setting must never lock every phone out
    if path in _EXEMPT_PATHS:
        return None
    if "mobile" not in str(headers.get("x-platform", "")).lower():
        return None
    current = parse_version(headers.get("x-client-version"))
    if current is not None and _pad(current) >= _pad(minimum):
        return None
    return {
        "code": "UPGRADE_REQUIRED",
        "message": "This version of the app is no longer supported. Please update to continue.",
        "min_version": minimum_raw,
        "store_url": _store_url(),
    }
