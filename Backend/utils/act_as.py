"""Developer "act-as" sessions: the audited way for platform staff to work inside a customer company.

Replaces the X-Company-ID header / path `company_id` override that let a developer's browser name any company.

Model (see notes/AUTH_REDESIGN_PLAN.md, 3b):
  * A platform user is a user holding an active role named exactly DEVELOPER (no substring matching).
  * A platform user always keeps their own identity. To work in a customer company they start an act-as
    session for (company, effective role). It lives in Redis for one hour, is re-openable at will, is audited
    (who, which company, which role, when, from where) and raises an alert line.
  * No chaining: a session cannot be started while one is active (end it first).
  * Permissions inside a session are the developer superset (level 6 passes every role check), so a session
    can do everything a user, manager, admin or super-admin of that company can. The effective role recorded
    here is for audit and for UIs that want to simulate that role.
  * Hard rules: an act-as session cannot reach credentials (see `forbid_under_act_as`), and only platform users
    may create or promote developers (see `assert_may_grant_role`).

In strict mode (AUTH_STRICT_IDENTITY) a developer has NO cross-company access without an active session for
that company (utils/db/permissions.check_company_access). Outside strict mode the legacy header override keeps
working so existing clients are unaffected.
"""
from __future__ import annotations

import json
import logging
import time
import uuid
from typing import Any, Dict, Optional

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

SESSION_TTL_SECONDS = 3600
ALLOWED_ROLES = ("user", "manager", "admin", "super_admin")
_KEY = "lucid:actas:{}"


def _redis():
    from utils.redis_client import redis_client

    return redis_client


def _norm_role(name: Any) -> str:
    return str(name or "").strip().lower().replace("-", "_").replace(" ", "_")


def role_is_developer(name: Any, level: Any = None) -> bool:
    """Exact match: only the role literally named DEVELOPER (any case, - or space as _). A role such as
    'developer_support' or 'sub-admin' is NOT a developer."""
    return _norm_role(name) == "developer"


async def is_platform_user(user_id: Optional[str]) -> bool:
    """True when the user holds an active DEVELOPER role. Cached for 5 minutes per claims version, so any
    change to the user (role assignment, deactivation) is seen on the next request."""
    if not user_id:
        return False
    try:
        from utils.claims_version import current_cv

        cv = current_cv(user_id, None)
        cache_key = f"lucid:platform:{user_id}:{cv if cv is not None else 'x'}"
        try:
            hit = _redis().get(cache_key)
            if hit is not None:
                return hit == "1"
        except Exception:
            pass

        from utils.auth_bridge import get_service_supabase_client

        rows = (
            get_service_supabase_client()
            .table("user_role_assignments")
            .select("is_active, role:roles(name)")
            .eq("user_id", str(user_id))
            .execute()
            .data
            or []
        )
        result = False
        for row in rows:
            if row.get("is_active") is False:
                continue
            role = row.get("role") or {}
            if isinstance(role, list) and role:
                role = role[0]
            if isinstance(role, dict) and role_is_developer(role.get("name")):
                result = True
                break
        try:
            _redis().setex(cache_key, 300, "1" if result else "0")
        except Exception:
            pass
        return result
    except Exception as exc:
        logger.warning("act_as.is_platform_user failed for %s: %s", user_id, exc)
        return False  # cannot prove it: not a platform user


def get_active_session(user_id: Optional[str]) -> Optional[Dict[str, Any]]:
    if not user_id:
        return None
    try:
        raw = _redis().get(_KEY.format(user_id))
        if not raw:
            return None
        session = json.loads(raw)
        if float(session.get("expires_at", 0)) <= time.time():
            return None
        return session
    except Exception:
        return None  # Redis down: no session (fails closed for cross-company access)


def start_session(user_id: str, company_id: str, role: str, reason: Optional[str] = None) -> Dict[str, Any]:
    now = time.time()
    session = {
        "session_id": str(uuid.uuid4()),
        "user_id": str(user_id),
        "company_id": str(company_id),
        "role": role,
        "reason": (reason or "")[:200] or None,
        "started_at": now,
        "expires_at": now + SESSION_TTL_SECONDS,
    }
    _redis().setex(_KEY.format(user_id), SESSION_TTL_SECONDS, json.dumps(session))
    return session


def end_session(user_id: str) -> Optional[Dict[str, Any]]:
    session = get_active_session(user_id)
    try:
        _redis().delete(_KEY.format(user_id))
    except Exception as exc:
        logger.warning("act_as.end_session could not delete the session for %s: %s", user_id, exc)
    return session


def forbid_under_act_as(auth_ctx) -> None:
    """Hard rule: while acting inside a customer company a developer cannot touch credentials (passwords,
    stored OAuth/integration tokens). Call from endpoints that read or change them."""
    user_id = getattr(auth_ctx, "user_id", None)
    if get_active_session(user_id):
        raise HTTPException(status_code=403, detail="This action is not allowed during an act-as session")


def forbid_credentials_under_act_as(request: Request) -> None:
    """Router/endpoint dependency form of the hard rule. Uses the identity the middleware already verified for
    this request; calls with no bearer identity (provider OAuth redirects, webhooks) are not a developer session
    and pass."""
    forbid_under_act_as(getattr(getattr(request, "state", None), "auth_ctx", None))


async def assert_may_grant_role(auth_ctx, role_name: Any = None, role_level: Any = None) -> None:
    """Only platform users may create or promote developers."""
    is_dev_role = role_is_developer(role_name)
    try:
        is_dev_role = is_dev_role or (role_level is not None and int(role_level) >= 6)
    except Exception:
        pass
    if not is_dev_role:
        return
    if not await is_platform_user(getattr(auth_ctx, "user_id", None)):
        raise HTTPException(status_code=403, detail="Only developers can grant the developer role")
