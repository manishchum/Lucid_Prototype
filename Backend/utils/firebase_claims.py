"""Server-set Firebase custom claims: the identity the DATABASE (Supabase Third-Party Auth) and the backend trust.

Claim names (deliberately NOT `user_id`: Firebase ID tokens already carry a standard `user_id` claim = the
Firebase uid, and `uid`/`sub` are read by auth_bridge):

    role             "authenticated"  (required by Supabase Third-Party Auth to select the Postgres role)
    app_user_id      internal users.user_id (uuid)
    app_company_id   internal users.company_id (uuid) or absent
    app_cv           claims version at the time of issue (utils/claims_version.py)

Rules: claims are MERGED into the user's existing custom claims (never overwritten); only the keys above are
touched; nothing client-controlled is ever copied into a claim; Firebase limits custom claims to 1000 bytes
and we use well under 200.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

MANAGED_KEYS = ("role", "app_user_id", "app_company_id", "app_cv")
LEGACY_KEYS_TO_REMOVE = ("user_id", "company_id")  # created by an early spike; collide with standard claims


def desired_claims(user_id: str, company_id: Optional[str], cv: Optional[int]) -> Dict[str, Any]:
    claims: Dict[str, Any] = {"role": "authenticated", "app_user_id": str(user_id)}
    if company_id:
        claims["app_company_id"] = str(company_id)
    if cv is not None:
        claims["app_cv"] = int(cv)
    return claims


def merge_claims(existing: Optional[Dict[str, Any]], desired: Dict[str, Any]) -> Dict[str, Any]:
    """Existing custom claims with our managed keys replaced (and stale managed keys dropped)."""
    merged = {k: v for k, v in (existing or {}).items() if k not in MANAGED_KEYS and k not in LEGACY_KEYS_TO_REMOVE}
    merged.update(desired)
    return merged


def token_claims_match(token_claims: Dict[str, Any], user_id: str, company_id: Optional[str], cv: Optional[int]) -> bool:
    """Does the verified token already carry exactly the identity we would issue now?"""
    if token_claims.get("role") != "authenticated":
        return False
    if str(token_claims.get("app_user_id") or "") != str(user_id):
        return False
    if str(token_claims.get("app_company_id") or "") != str(company_id or ""):
        return False
    if cv is not None and token_claims.get("app_cv") != cv:
        return False
    return True


_pending: set = set()
_DEBOUNCE_SECONDS = 120


def sync_enabled_for(user_id: str) -> bool:
    """Writing claims changes real Firebase users, and dev and production share one Firebase project, so the
    sync is OFF unless explicitly enabled:

        AUTH_CLAIMS_SYNC_ENABLED=true              turn the sync on
        AUTH_CLAIMS_SYNC_USER_IDS=<uuid>,<uuid>    optional allowlist; when set, only these users are synced
    """
    import os

    if os.getenv("AUTH_CLAIMS_SYNC_ENABLED", "false").strip().lower() not in ("1", "true", "yes"):
        return False
    allow = {x.strip() for x in os.getenv("AUTH_CLAIMS_SYNC_USER_IDS", "").split(",") if x.strip()}
    return not allow or str(user_id) in allow


def claims_refresh_needed(token_claims: Dict[str, Any], user_id: str, company_id: Optional[str]) -> bool:
    """Called per request after the token was verified and the app user resolved.

    Returns True when the token does not carry the identity we would issue now. In that case a background
    sync is started (at most once per user per 2 minutes, across workers) and the caller should tell the
    client to refresh its token (`X-Auth-Refresh`). Only Firebase-issued tokens are considered (the
    Supabase-minted HS256 tokens carry their own claims). Never raises, never blocks the request.
    """
    try:
        if not sync_enabled_for(user_id):
            return False
        if not token_claims.get("firebase"):
            return False  # not a Firebase ID token
        firebase_uid = str(token_claims.get("uid") or token_claims.get("sub") or "")
        if not firebase_uid:
            return False
        from utils.claims_version import current_cv

        cv = current_cv(user_id, company_id)
        if token_claims_match(token_claims, user_id, company_id, cv):
            return False

        import asyncio

        try:
            from utils.redis_client import redis_client

            if not redis_client.set(f"lucid:claims_sync:{firebase_uid}", "1", nx=True, ex=_DEBOUNCE_SECONDS):
                return True  # a sync was started recently: still stale for this token, do not start another
        except Exception:
            pass  # Redis down: sync anyway (Firebase call is idempotent)

        fut = asyncio.get_running_loop().run_in_executor(None, sync_user_claims, firebase_uid, user_id, company_id, cv)
        _pending.add(fut)
        fut.add_done_callback(_pending.discard)
        return True
    except Exception as exc:
        logger.debug("firebase_claims: refresh check skipped: %s", exc)
        return False


def _identity_is_trusted(firebase_uid: str, user_id: str, email_verified: bool) -> bool:
    """May this Firebase account be handed a signed claim naming `user_id`?

    A signed claim is trusted by the database directly, so it must not be minted from a weak match. Yes when
    the Firebase uid is explicitly linked to that user (user_firebase_uids / users.firebase_uid), which is how
    OTP and password logins are bound. Otherwise (the backend resolved the user only by email) only when the
    provider has VERIFIED that email; an unverified email proves nothing about who owns it.
    """
    try:
        from utils.auth_bridge import get_service_supabase_client

        client = get_service_supabase_client()
        rows = (
            client.table("user_firebase_uids").select("user_id").eq("firebase_uid", firebase_uid).limit(1).execute().data
            or []
        )
        if rows:
            return str(rows[0].get("user_id")) == str(user_id)  # linked to someone else => never
        legacy = (
            client.table("users").select("user_id").eq("firebase_uid", firebase_uid).eq("user_id", user_id).limit(1).execute().data
            or []
        )
        if legacy:
            return True
    except Exception as exc:
        logger.warning("firebase_claims: trust lookup failed for %s: %s", firebase_uid, exc)
        return False  # cannot prove the link: do not mint
    return bool(email_verified)


def sync_user_claims(firebase_uid: str, user_id: str, company_id: Optional[str], cv: Optional[int]) -> bool:
    """Write the managed claims for one Firebase user. Returns True when a write happened. Never raises."""
    try:
        from firebase_admin import auth as firebase_auth
        from utils.auth import _ensure_firebase_admin_initialized

        _ensure_firebase_admin_initialized()
        record = firebase_auth.get_user(firebase_uid)
        if not _identity_is_trusted(firebase_uid, user_id, bool(record.email_verified)):
            logger.warning("firebase_claims: refusing to mint claims for %s (identity not linked/verified)", firebase_uid)
            return False
        merged = merge_claims(record.custom_claims, desired_claims(user_id, company_id, cv))
        if merged == (record.custom_claims or {}):
            return False
        firebase_auth.set_custom_user_claims(firebase_uid, merged)
        return True
    except Exception as exc:
        logger.warning("firebase_claims: sync failed for %s: %s", firebase_uid, exc)
        return False


def revoke_enabled() -> bool:
    """AUTH_REVOKE_TOKENS_ON_DEACTIVATE=true. Off by default: dev and production share one Firebase project, so a
    deactivation performed while testing on the dev backend would sign a real production user out."""
    import os

    return os.getenv("AUTH_REVOKE_TOKENS_ON_DEACTIVATE", "false").strip().lower() in ("1", "true", "yes")


def revoke_user_sessions(user_id: str) -> Dict[str, Any]:
    """End every session of a deactivated user: delete their device sessions (Redis) and revoke their Firebase
    refresh tokens, so no new ID token can be minted. Existing ID tokens are already refused by the claims-version
    bump (identity cache) and last at most one hour at the database. Never raises; returns what it did."""
    done: Dict[str, Any] = {"device_sessions": 0, "firebase_uids": 0}
    try:
        from utils.redis_client import redis_client

        for platform in ("web", "mobile"):
            try:
                done["device_sessions"] += int(redis_client.delete(f"session:{user_id}:{platform}") or 0)
            except Exception:
                pass
        try:
            from utils.auth import _DEVICE_SESSION_L1_CACHE

            for platform in ("web", "mobile"):
                _DEVICE_SESSION_L1_CACHE.pop(f"session:{user_id}:{platform}", None)
        except Exception:
            pass
    except Exception as exc:
        logger.warning("firebase_claims: device session cleanup failed for %s: %s", user_id, exc)

    try:
        from firebase_admin import auth as firebase_auth
        from utils.auth import _ensure_firebase_admin_initialized
        from utils.auth_bridge import get_service_supabase_client

        client = get_service_supabase_client()
        uids = {
            str(r.get("firebase_uid"))
            for r in (client.table("user_firebase_uids").select("firebase_uid").eq("user_id", user_id).execute().data or [])
            if r.get("firebase_uid")
        }
        legacy = client.table("users").select("firebase_uid").eq("user_id", user_id).limit(1).execute().data or []
        uids.update(str(r["firebase_uid"]) for r in legacy if r.get("firebase_uid"))

        _ensure_firebase_admin_initialized()
        for uid in uids:
            try:
                firebase_auth.revoke_refresh_tokens(uid)
                done["firebase_uids"] += 1
            except Exception as exc:
                logger.warning("firebase_claims: could not revoke refresh tokens for %s: %s", uid, exc)
    except Exception as exc:
        logger.warning("firebase_claims: revoke failed for %s: %s", user_id, exc)
    return done
