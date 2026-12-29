"""
Guard for granting roles: nobody may hand out a role above their own level, and the DEVELOPER
role (internal staff) can only be granted by an existing developer.

Used by every path that creates or reactivates a user_role_assignments row.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional, Tuple

from ..auth_bridge import get_service_supabase_client

DEVELOPER_LEVEL = 6


def _effective_level(level, name) -> int:
    """Same level resolution as check_user_permission (role name can raise the level)."""
    try:
        lvl = int(level or 0)
    except Exception:
        lvl = 0
    n = str(name or "").strip().lower().replace("-", "_").replace(" ", "_")
    if "developer" in n:
        lvl = max(lvl, DEVELOPER_LEVEL)
    elif "super_admin" in n or "superadmin" in n or "ceo" in n:
        lvl = max(lvl, 4)
    elif "admin" in n:
        lvl = max(lvl, 3)
    elif "manager" in n:
        lvl = max(lvl, 2)
    return lvl


def same_or_invalid_user(a, b) -> bool:
    """
    True when both ids are the same user, or when either is not a valid UUID (fail closed).
    Compares parsed UUIDs, so case, braces, 'urn:uuid:' and missing hyphens cannot hide a match.
    """
    try:
        return uuid.UUID(str(a).strip()) == uuid.UUID(str(b).strip())
    except Exception:
        return True


def _is_live(assignment: dict, now: datetime) -> bool:
    """Active and not expired. An unparseable expiry counts as expired (fail closed)."""
    if assignment.get("is_active") is False:
        return False
    exp = assignment.get("expires_at")
    if exp in (None, ""):
        return True
    try:
        dt = datetime.fromisoformat(str(exp).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt > now
    except Exception:
        return False


def requester_max_level(db, requesting_user_id: str, now: Optional[datetime] = None) -> int:
    """
    Highest level among the requester's live (active, unexpired) role assignments.
    Read fresh (no cache) so a just-expired or revoked role cannot still be used to grant roles.
    """
    now = now or datetime.now(timezone.utc)
    resp = (
        db.table("user_role_assignments")
        .select("is_active, expires_at, role:roles(level, name)")
        .eq("user_id", requesting_user_id)
        .execute()
    )
    best = 0
    for a in getattr(resp, "data", None) or []:
        if not _is_live(a, now):
            continue
        node = a.get("role") or {}
        if isinstance(node, list):
            node = node[0] if node else {}
        if not isinstance(node, dict):
            node = {}
        best = max(best, _effective_level(node.get("level"), node.get("name")))
    return best


async def can_grant_role(
    requesting_user_id: str,
    role_id: Optional[str],
    target_user_id: str,
) -> Tuple[bool, Optional[str]]:
    """
    Return (allowed, error_message). Fails closed on any lookup problem or invalid id.
    Nobody grants (or reactivates/extends) a role for themselves: someone else must do it.
    `target_user_id` is required so no caller can skip the self-grant check.
    """
    if not role_id:
        return False, "role_id is required"
    if same_or_invalid_user(requesting_user_id, target_user_id):
        return False, "Permission denied: you cannot grant a role to yourself"
    try:
        db = get_service_supabase_client()
        resp = db.table("roles").select("level, name").eq("role_id", role_id).maybe_single().execute()
        role = getattr(resp, "data", None)
        if not role:
            return False, "Role not found"
        my_level = requester_max_level(db, requesting_user_id)
    except Exception:
        return False, "Could not verify the role being granted"

    level = _effective_level(role.get("level"), role.get("name"))

    if level >= DEVELOPER_LEVEL:
        if my_level < DEVELOPER_LEVEL:
            return False, "Permission denied: only a developer can grant the DEVELOPER role"
        return True, None

    if level > my_level:
        return False, "Permission denied: you cannot grant a role above your own level"
    return True, None
