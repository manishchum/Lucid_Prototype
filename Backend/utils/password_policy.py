"""Phase 3a: one-time passwords, forced first change, and retiring the shared default password.

Everything here is switched by environment variables and is OFF by default, so web, mobile and the current
backend behave exactly as before until you flip it:

  AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN=true   /api/auth/password-login no longer accepts the shared DEFAULT_PASSWORD
  AUTH_ONE_TIME_PASSWORD=true                new users get a server-generated random password (an admin can no longer
                                             choose one); it expires (ONE_TIME_PASSWORD_TTL_HOURS, default 72) and the
                                             user must change it before any API call except the change-password one
  ONE_TIME_PASSWORD_TTL_HOURS=72

Needs migrations/20261216_01_password_policy_columns.sql (users.must_change_password, users.temp_password_expires_at).
Firebase stays the source of truth for the credential; the bcrypt hash in users.password is kept in step because
/password-login still reads it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import string
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt

logger = logging.getLogger("lucid.password_policy")

PASSWORD_CHANGE_REQUIRED = "PASSWORD_CHANGE_REQUIRED"
PASSWORD_EXPIRED = "PASSWORD_EXPIRED"

# Reachable while a password change is outstanding: the change itself, and the two calls a client needs to sign in
# and bootstrap (they return the caller's own profile / register a device, nothing tenant-wide).
_ALWAYS_EXEMPT = ("/", "/health", "/docs", "/openapi.json", "/redoc")
_CHANGE_EXEMPT = ("/api/change-password",)
_BOOTSTRAP_EXEMPT = ("/api/auth/me", "/api/auth/session")

_STATE_CACHE_TTL = 60  # seconds; every write below invalidates it, so this only bounds a missed invalidation


def _flag(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() in ("1", "true", "yes")


def default_password_login_disabled() -> bool:
    return _flag("AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN")


def one_time_password_enabled() -> bool:
    return _flag("AUTH_ONE_TIME_PASSWORD")


def one_time_password_ttl_hours() -> int:
    try:
        return max(1, int(os.getenv("ONE_TIME_PASSWORD_TTL_HOURS", "72")))
    except ValueError:
        return 72


def generate_one_time_password(length: int = 16) -> str:
    """Cryptographically random; always has a lower, upper, digit and symbol. Avoids look-alike characters because
    the user has to type it from an email."""
    lower = "abcdefghijkmnopqrstuvwxyz"       # no l
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"         # no I, O
    digits = "23456789"                        # no 0, 1
    symbols = "@#$%&*+=?"
    length = max(12, length)
    chars = [secrets.choice(lower), secrets.choice(upper), secrets.choice(digits), secrets.choice(symbols)]
    pool = lower + upper + digits + symbols
    chars += [secrets.choice(pool) for _ in range(length - len(chars))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def is_weak_or_default(new_password: str, current_password: Optional[str] = None) -> Optional[str]:
    """Reason a new password is refused, or None. Never accepts the shared default or the password being replaced."""
    candidate = (new_password or "").strip()
    default = (os.getenv("DEFAULT_PASSWORD") or "").strip()
    if default and candidate == default:
        return "The new password must not be the default password."
    if current_password is not None and candidate == (current_password or "").strip():
        return "The new password must be different from the current password."
    return None


# ------------------------------------------------------------------ state (cached)

def _cache_key(user_id: str) -> str:
    return f"lucid:pwdchg:{user_id}"


def _client():
    from utils.auth_bridge import get_service_supabase_client
    return get_service_supabase_client()


def _redis():
    from utils.redis_client import redis_client
    return redis_client


def invalidate_password_state(user_id: str) -> None:
    try:
        _redis().delete(_cache_key(str(user_id)))
    except Exception:
        pass


def _load_row(user_id: str) -> dict:
    """{'m': must_change, 'e': expiry epoch or None}. Cached briefly in Redis."""
    key = _cache_key(user_id)
    try:
        cached = _redis().get(key)
        if cached:
            return json.loads(cached)
    except Exception:
        pass
    rows = (
        _client().table("users").select("must_change_password,temp_password_expires_at")
        .eq("user_id", user_id).limit(1).execute().data
        or []
    )
    row = rows[0] if rows else {}
    expires = row.get("temp_password_expires_at")
    epoch = None
    if expires:
        try:
            epoch = datetime.fromisoformat(str(expires).replace("Z", "+00:00")).timestamp()
        except ValueError:
            epoch = None
    state = {"m": bool(row.get("must_change_password")), "e": epoch}
    try:
        _redis().setex(key, _STATE_CACHE_TTL, json.dumps(state))
    except Exception:
        pass
    return state


def password_change_state(user_id: str, now: Optional[float] = None) -> Optional[str]:
    """None (nothing outstanding), PASSWORD_CHANGE_REQUIRED, or PASSWORD_EXPIRED."""
    state = _load_row(str(user_id))
    if not state.get("m"):
        return None
    expires = state.get("e")
    if expires is not None and (now if now is not None else time.time()) >= float(expires):
        return PASSWORD_EXPIRED
    return PASSWORD_CHANGE_REQUIRED


def password_gate_response(user_id: Optional[str], path: str) -> Optional[dict]:
    """The 403 body for a request that must be stopped, else None. Off unless AUTH_ONE_TIME_PASSWORD is on.
    Fails OPEN on an infrastructure error: this switch guards a hygiene rule, and a database blip must not lock
    every user out (the error is logged)."""
    if not user_id or not one_time_password_enabled():
        return None
    if path in _ALWAYS_EXEMPT:
        return None
    try:
        state = password_change_state(str(user_id))
    except Exception as exc:
        logger.warning("[password-gate] could not read password state for %s: %s", user_id, exc)
        return None
    if state is None:
        return None
    if state == PASSWORD_CHANGE_REQUIRED and (path in _CHANGE_EXEMPT or path in _BOOTSTRAP_EXEMPT):
        return None
    if state == PASSWORD_EXPIRED and path in _BOOTSTRAP_EXEMPT:
        return None
    if state == PASSWORD_EXPIRED:
        return {
            "code": PASSWORD_EXPIRED,
            "message": "Your one-time password has expired. Ask your administrator to send you a new one.",
        }
    return {
        "code": PASSWORD_CHANGE_REQUIRED,
        "message": "You must set your own password before continuing.",
        "change_password_path": "/api/change-password",
    }


def assert_password_gate(user_id: Optional[str], path: str) -> None:
    """Raise 403 with the gate body when a pending password change must stop this request (see password_gate_response).
    Used by the shared auth builders so doors other than the HTTP middleware (dependencies, WebSockets) are covered."""
    blocked = password_gate_response(user_id, path)
    if blocked:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail=blocked)


# ------------------------------------------------------------------ writes

def _hash(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def mark_password_change_required(user_id: str, plain_password: str) -> datetime:
    """Record that the user's credential is a one-time password: store its hash, flag the account, set the expiry."""
    expires = datetime.now(timezone.utc) + timedelta(hours=one_time_password_ttl_hours())
    _client().table("users").update({
        "password": _hash(plain_password),
        "must_change_password": True,
        "temp_password_expires_at": expires.isoformat(),
    }).eq("user_id", str(user_id)).execute()
    invalidate_password_state(user_id)
    return expires


def store_password_hash(user_id: str, new_password: str) -> None:
    """Keep users.password in step with a password the user just chose. Always done (switch on or off): password-login
    still accepts the stored hash, so a stale one would keep an OLD password working and re-sync it into Firebase."""
    _client().table("users").update({"password": _hash(new_password)}).eq("user_id", str(user_id)).execute()


def matches_stored_hash(user_id: str, candidate: str) -> bool:
    """True when `candidate` is the password currently stored for the user (used to refuse 'changing' a one-time
    password to itself, whatever provider the user signed in with)."""
    rows = _client().table("users").select("password").eq("user_id", str(user_id)).limit(1).execute().data or []
    stored = (rows[0].get("password") if rows else None) or ""
    if not stored:
        return False
    try:
        return bcrypt.checkpw(candidate.encode("utf-8"), stored.encode("utf-8"))
    except Exception:
        return False


def clear_password_change_required(user_id: str, new_password: Optional[str] = None) -> None:
    """The user chose their own password: drop the flag and the expiry, and keep the stored hash in step."""
    update = {"must_change_password": False, "temp_password_expires_at": None}
    if new_password:
        update["password"] = _hash(new_password)
    _client().table("users").update(update).eq("user_id", str(user_id)).execute()
    invalidate_password_state(user_id)


def issue_one_time_password(user_id: str, firebase_uid: str) -> tuple[str, datetime]:
    """New one-time password for an existing account (resend). Sets it in Firebase, revokes the sessions that used the
    old credential, and flags the account. Returns (plain password, expiry); the plain value goes only into the email."""
    from utils.auth import _ensure_firebase_admin_initialized
    from firebase_admin import auth as firebase_auth

    _ensure_firebase_admin_initialized()
    plain = generate_one_time_password()
    firebase_auth.update_user(firebase_uid, password=plain)
    firebase_auth.revoke_refresh_tokens(firebase_uid)
    expires = mark_password_change_required(user_id, plain)
    return plain, expires


async def issue_one_time_password_async(user_id: str, firebase_uid: str) -> tuple[str, datetime]:
    return await asyncio.to_thread(issue_one_time_password, user_id, firebase_uid)
