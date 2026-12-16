"""Phase 3b: per-account lockout for password checks.

  AUTH_ACCOUNT_LOCKOUT=true                 turn it on (default off)
  AUTH_LOCKOUT_MAX_FAILURES=5               wrong passwords inside the window before the account locks
  AUTH_LOCKOUT_WINDOW_SECONDS=900           the failures must fall inside this window
  AUTH_LOCKOUT_SECONDS=900                  how long the lock lasts

Keyed by the email address a caller TYPED, whether or not an account exists for it, so the response gives nothing
away about which addresses are registered. The key stores only a hash. Counters live in Redis and are atomic (INCR).
Redis being unreachable fails OPEN (logged): a cache outage must not lock every user out.

Covers /api/auth/password-login and the current-password check of /api/change-password. It cannot cover someone
who talks to Firebase directly; Firebase applies its own throttling there.
The usual trade-off applies: anyone who knows an address can lock that account for the lock period by failing on
purpose. The lock is short and self-clearing, and a successful sign-in is impossible while it holds.
"""
from __future__ import annotations

import hashlib
import logging
import os
from typing import Optional

from fastapi import HTTPException

logger = logging.getLogger("lucid.login_lockout")


def lockout_enabled() -> bool:
    return os.getenv("AUTH_ACCOUNT_LOCKOUT", "false").strip().lower() in ("1", "true", "yes")


def _int_env(name: str, default: int, minimum: int = 1) -> int:
    try:
        return max(minimum, int(os.getenv(name, str(default))))
    except ValueError:
        return default


def max_failures() -> int:
    return _int_env("AUTH_LOCKOUT_MAX_FAILURES", 5)


def window_seconds() -> int:
    return _int_env("AUTH_LOCKOUT_WINDOW_SECONDS", 900, 30)


def lock_seconds() -> int:
    return _int_env("AUTH_LOCKOUT_SECONDS", 900, 30)


def _id(identifier: str) -> str:
    return hashlib.sha256((identifier or "").strip().lower().encode("utf-8")).hexdigest()[:32]


def _fail_key(identifier: str) -> str:
    return f"lucid:lockout:fail:{_id(identifier)}"


def _lock_key(identifier: str) -> str:
    return f"lucid:lockout:lock:{_id(identifier)}"


def _redis():
    from utils.redis_client import redis_client
    return redis_client


def locked_for(identifier: str) -> int:
    """Seconds left on the lock, 0 when not locked (or when the switch is off / Redis is down)."""
    if not lockout_enabled() or not identifier:
        return 0
    try:
        ttl = _redis().ttl(_lock_key(identifier))
        return int(ttl) if ttl and int(ttl) > 0 else 0
    except Exception as exc:
        logger.warning("[lockout] could not read lock state: %s", exc)
        return 0


def enforce(identifier: str) -> None:
    """Raise 429 (with Retry-After) while the identifier is locked. Call BEFORE checking the password."""
    remaining = locked_for(identifier)
    if remaining:
        raise HTTPException(
            status_code=429,
            detail="Too many failed sign-in attempts. Please try again later.",
            headers={"Retry-After": str(remaining)},
        )


def register_failure(identifier: str) -> bool:
    """Count one wrong password. Returns True when this failure locked the identifier."""
    if not lockout_enabled() or not identifier:
        return False
    try:
        r = _redis()
        key = _fail_key(identifier)
        count = int(r.incr(key))
        if count == 1:
            r.expire(key, window_seconds())
        if count >= max_failures():
            r.setex(_lock_key(identifier), lock_seconds(), "1")
            r.delete(key)
            logger.warning("[lockout] locked identifier %s for %ss after %s failures", _id(identifier)[:8], lock_seconds(), count)
            return True
    except Exception as exc:
        logger.warning("[lockout] could not record a failure: %s", exc)
    return False


def register_success(identifier: str) -> None:
    """A correct password clears the failure count."""
    if not lockout_enabled() or not identifier:
        return
    try:
        _redis().delete(_fail_key(identifier))
    except Exception:
        pass


def attempts_left(identifier: str) -> Optional[int]:
    """Remaining wrong guesses before the lock (None when off). Used by tests and diagnostics."""
    if not lockout_enabled():
        return None
    try:
        used = int(_redis().get(_fail_key(identifier)) or 0)
    except Exception:
        return None
    return max(0, max_failures() - used)
