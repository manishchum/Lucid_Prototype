from typing import Dict, Any, Optional
from ..auth_bridge import get_service_supabase_client
import uuid as _uuid
from ..supabase_client import supabase
from utils.redis_client import get_cache, set_cache

# ==================== PERMISSION HELPERS ====================

def _resolve_user_id_for_permissions(service_supabase, user_id: Optional[str]) -> Optional[str]:
    if not user_id:
        return None

    try:
        _uuid.UUID(str(user_id))
        return str(user_id)
    except Exception:
        pass

    try:
        resp = (
            service_supabase
            .table('users')
            .select('user_id')
            .eq('firebase_uid', str(user_id))
            .maybe_single()
            .execute()
        )
        data = getattr(resp, 'data', None)
        if isinstance(data, dict) and data.get('user_id'):
            return str(data.get('user_id'))
    except Exception:
        return None

    return None


async def check_user_permission(user_id: str, required_role: str) -> bool:
    """
    Determine if user has at least the required role level.
    - Reads active role assignments and roles.level from DB.
    - Accepts synonyms for common role names (e.g. 'company_admin' -> ADMIN).
    """
    try:
        service_supabase = get_service_supabase_client()
        # If caller provided a Firebase UID (legacy X-User-ID), try to resolve it
        # to the internal `users.user_id` (UUID) to avoid invalid UUID errors
        # when querying DB columns typed as uuid.
        def _is_uuid(val: str) -> bool:
            try:
                _uuid.UUID(str(val))
                return True
            except Exception:
                return False

        def _resolve_firebase_uid_to_user_id(val: str) -> str:
            # If it's already a UUID, return as-is.
            if _is_uuid(val):
                return val
            try:
                resp = supabase.table('users').select('user_id').eq('firebase_uid', val).maybe_single().execute()
                data = getattr(resp, 'data', None)
                if isinstance(data, dict) and data.get('user_id'):
                    return str(data.get('user_id'))
            except Exception as e:
                # Don't fail here; we'll fall back to original value and let
                # the main query handle the absence of roles.
                print(f"[permissions] firebase_uid lookup failed: {e}")
            return val

        user_id = _resolve_firebase_uid_to_user_id(user_id)
        # normalize required_role to a level
        role_aliases = {
            'developer': 6, 'DEVELOPER': 6,
            'super_admin': 4, 'SUPER_ADMIN': 4, 'SUPERADMIN': 4, 'ceo': 4, 'CEO': 4,
            'admin': 3, 'ADMIN': 3, 'company_admin': 3,
            'manager': 2, 'Manager': 2,
            'user': 1, 'USER': 1
        }
        req_level = role_aliases.get(required_role, None)
        # if caller passed a numeric-like string, allow it
        if req_level is None:
            try:
                req_level = int(required_role)
            except Exception:
                # default to manager-level if unknown
                req_level = 2

        resolved_user_id = _resolve_user_id_for_permissions(service_supabase, user_id)
        if not resolved_user_id:
            return False

        cache_key = f"user_max_role_level:{resolved_user_id}"
        cached_level = get_cache(cache_key)
        if cached_level is not None:
            try:
                return int(cached_level) >= req_level
            except Exception:
                pass

        # fetch active role assignments for the user with joined role level
        resp = service_supabase.table('user_role_assignments').select('is_active, role:roles(level,name)').eq(
            'user_id', resolved_user_id
        ).execute()

        # Backward compatibility: NULL is_active is treated as active.
        assignments = [a for a in (resp.data or []) if a.get('is_active') is not False]
        if not assignments:
            set_cache(cache_key, 0, ttl=60)
            return False

        # compute max level from assigned roles
        max_level = 0
        for a in assignments:
            role_node = a.get('role') or {}
            if isinstance(role_node, list) and role_node:
                role_node = role_node[0]
            if not isinstance(role_node, dict):
                role_node = {}
            level = role_node.get('level') or 0
            try:
                level = int(level)
            except Exception:
                level = 0
            role_name = str(role_node.get('name') or a.get('name') or '').strip().lower().replace('-', '_').replace(' ', '_')
            if 'developer' in role_name:
                level = max(level, 6)
            elif 'super_admin' in role_name or 'superadmin' in role_name or 'ceo' in role_name:
                level = max(level, 4)
            elif 'admin' in role_name or 'company_admin' in role_name:
                level = max(level, 3)
            elif 'manager' in role_name:
                level = max(level, 2)
            elif 'user' in role_name:
                level = max(level, 1)

            if level > max_level:
                max_level = level

        set_cache(cache_key, max_level, ttl=60)
        return max_level >= req_level
    except Exception as e:
        print(f"[check_user_permission] exception: {e}")
        return False


def invalidate_user_role_cache(user_id: str) -> None:
    """Immediately invalidates the cached max role level for a user upon role assignment or revocation."""
    if not user_id:
        return
    try:
        from utils.redis_client import redis_client
        redis_client.delete(f"user_max_role_level:{user_id}")
    except Exception as e:
        print(f"[permissions] Error invalidating user_max_role_level cache for {user_id}: {e}")


async def _check_company_access_strict(user_id: str, company_id: str) -> bool:
    """Strict mode: your own company, or - for a platform user - the company of an ACTIVE act-as session.
    There is no standing cross-company bypass, so a bug cannot read every tenant at once, and no 1h cache of a
    developer's "yes". The home company is read per call from a short cache keyed by the claims version."""
    try:
        from utils import act_as
        from utils.claims_version import current_cv

        service_supabase = get_service_supabase_client()
        resolved_user_id = _resolve_user_id_for_permissions(service_supabase, user_id)
        if not resolved_user_id:
            return False

        cv = current_cv(resolved_user_id, None)
        key = f"lucid:home_company:{resolved_user_id}:{cv if cv is not None else 'x'}"
        home = get_cache(key)
        if home is None:
            resp = service_supabase.table('users').select('company_id').eq('user_id', resolved_user_id).maybe_single().execute()
            home = str((resp.data or {}).get('company_id') or '')
            set_cache(key, home or '', ttl=300)
        if home and str(home) == str(company_id):
            return True

        session = act_as.get_active_session(resolved_user_id)
        if session and str(session.get('company_id')) == str(company_id):
            return await act_as.is_platform_user(resolved_user_id)
        return False
    except Exception as e:
        print(f"[check_company_access/strict] exception: {e}")
        return False


async def check_company_access(user_id: str, company_id: str) -> bool:
    """
    Ensure the user belongs to the given company_id with Redis cache.
    """
    if not user_id or not company_id:
        return False

    from utils.auth import strict_identity_enabled

    if strict_identity_enabled():
        return await _check_company_access_strict(user_id, company_id)

    cache_key = f"user_company_access:{user_id}:{company_id}"
    cached = get_cache(cache_key)
    if cached is not None:
        return bool(cached)

    try:
        service_supabase = get_service_supabase_client()
        # Developers can operate across companies.
        if await check_user_permission(user_id, 'developer'):
            set_cache(cache_key, 1, ttl=3600)
            return True

        resolved_user_id = _resolve_user_id_for_permissions(service_supabase, user_id)
        if not resolved_user_id:
            set_cache(cache_key, 0, ttl=300)
            return False

        resp = service_supabase.table('users').select('company_id').eq('user_id', resolved_user_id).maybe_single().execute()
        if not resp.data:
            set_cache(cache_key, 0, ttl=300)
            return False

        has_access = str(resp.data.get('company_id')) == str(company_id)
        set_cache(cache_key, 1 if has_access else 0, ttl=3600)
        return has_access
    except Exception as e:
        print(f"[check_company_access] exception: {e}")
        return False