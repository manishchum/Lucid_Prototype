"""Counts requests that still carry caller-supplied identity headers.

Purpose: the auth redesign removes trust in X-User-ID / X-Company-ID. Before the cut we need to know who
still sends them (platform, client version, route), so the update gate and the cut are data-driven.

This module only OBSERVES. It never changes how a request is authenticated, never raises, and fails open
when Redis is unavailable. Counters live in one Redis hash per UTC day:

    lucid:auth:legacy_hdr:<YYYYMMDD>   field "<platform>|<client_version>|<route>|<kind>|<has_bearer>"

kinds: "x-user-id", "x-company-id", "both". Hashes expire after 35 days.
"""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, timezone
from typing import Optional, Set

logger = logging.getLogger(__name__)

_KEY_PREFIX = "lucid:auth:legacy_hdr:"
_TTL_SECONDS = 35 * 24 * 3600
_SAFE = re.compile(r"[^A-Za-z0-9._/{}:-]")
_pending: Set[asyncio.Future] = set()


def _clean(value: Optional[str], default: str, limit: int = 48) -> str:
    if not value:
        return default
    return _SAFE.sub("_", value.strip())[:limit] or default


def build_field(headers, route_path: Optional[str]) -> Optional[str]:
    """Return the counter field for this request, or None when it carries no identity header."""
    has_user = bool(headers.get("x-user-id"))
    has_company = bool(headers.get("x-company-id"))
    if not (has_user or has_company):
        return None
    kind = "both" if (has_user and has_company) else ("x-user-id" if has_user else "x-company-id")
    auth = headers.get("authorization") or ""
    has_bearer = "yes" if auth.lower().startswith("bearer ") else "no"
    platform = _clean(headers.get("x-platform"), "unknown", 16).lower()
    version = _clean(headers.get("x-client-version"), "none", 16)
    return f"{platform}|{version}|{_clean(route_path, 'unmatched', 96)}|{kind}|{has_bearer}"


def _incr(field: str) -> None:
    try:
        from utils.redis_client import redis_client

        key = _KEY_PREFIX + datetime.now(timezone.utc).strftime("%Y%m%d")
        pipe = redis_client.pipeline()
        pipe.hincrby(key, field, 1)
        pipe.expire(key, _TTL_SECONDS)
        pipe.execute()
    except Exception as exc:  # fail open: telemetry must never affect a request
        logger.debug("auth telemetry skipped: %s", exc)


def record_legacy_header_use(request) -> None:
    """Fire-and-forget. Call after routing so the route template is known."""
    try:
        route = request.scope.get("route")
        field = build_field(request.headers, getattr(route, "path", None))
        if field is None:
            return
        loop = asyncio.get_running_loop()
        fut = loop.run_in_executor(None, _incr, field)
        _pending.add(fut)
        fut.add_done_callback(_pending.discard)
    except Exception as exc:
        logger.debug("auth telemetry skipped: %s", exc)
