"""
Guard for granting roles: nobody may hand out a role above their own level, and the DEVELOPER
role (internal staff) can only be granted by an existing developer.

Used by every path that creates or reactivates a user_role_assignments row.
"""
from __future__ import annotations

from typing import Optional, Tuple

from ..auth_bridge import get_service_supabase_client
from .permissions import check_user_permission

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


async def can_grant_role(requesting_user_id: str, role_id: Optional[str]) -> Tuple[bool, Optional[str]]:
    """Return (allowed, error_message). Fails closed on any lookup problem."""
    if not role_id:
        return False, "role_id is required"
    try:
        resp = (
            get_service_supabase_client()
            .table("roles")
            .select("level, name")
            .eq("role_id", role_id)
            .maybe_single()
            .execute()
        )
        role = getattr(resp, "data", None)
    except Exception:
        return False, "Could not verify the role being granted"
    if not role:
        return False, "Role not found"

    level = _effective_level(role.get("level"), role.get("name"))

    if level >= DEVELOPER_LEVEL:
        if not await check_user_permission(requesting_user_id, "developer"):
            return False, "Permission denied: only a developer can grant the DEVELOPER role"
        return True, None

    if level > 0 and not await check_user_permission(requesting_user_id, str(level)):
        return False, "Permission denied: you cannot grant a role above your own level"
    return True, None
