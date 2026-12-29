from typing import Dict, Any, Optional
from ..auth_bridge import get_service_supabase_client
from .permissions import check_user_permission, check_company_access

# ==================== ROLE OPERATIONS ====================

async def get_all_roles(requesting_user_id: str) -> Dict[str, Any]:
    """
    Fetch all available roles from the roles table.
    Permission: Any authenticated user (for dropdowns).
    """
    try:
        service_supabase = get_service_supabase_client()
        response = service_supabase.table('roles').select('*').order('level').execute()
        return {"data": response.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}


# ==================== USER ROLE ASSIGNMENT OPERATIONS ====================

async def assign_user_role(
    requesting_user_id: str,
    target_user_id: str,
    role_data: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Create a new role assignment in user_role_assignments table.
    
    Schema fields:
    - user_id: UUID (required)
    - role_id: UUID (required)
    - scope_type: TEXT (required) - 'COMPANY', 'DEPARTMENT', 'TEAM', 'PROJECT'
    - scope_id: UUID (required)
    - assigned_by: UUID (auto-set to requesting_user_id)
    - expires_at: TIMESTAMP (optional)
    - notes: TEXT (optional)
    - is_active: BOOLEAN (defaults to true)
    
    Permission: company_admin+ in the same company.
    """
    try:
        service_supabase = get_service_supabase_client()
        # Fetch target user's company
        target_resp = service_supabase.table('users').select('company_id').eq(
            'user_id', target_user_id
        ).single().execute()
        
        if not target_resp.data:
            return {"data": None, "error": "Target user not found"}
        
        target_company = target_resp.data['company_id']
        
        # Normalize and validate scope_type
        scope_type = (role_data.get('scope_type') or '').upper()
        valid_scope_types = ['COMPANY', 'DEPARTMENT', 'TEAM', 'PROJECT']
        
        if scope_type not in valid_scope_types:
            return {
                "data": None,
                "error": f"Invalid scope_type. Must be one of: {', '.join(valid_scope_types)}"
            }
        
        scope_id = role_data.get('scope_id')
        
        # Default company scope_id when missing and scope_type is COMPANY
        if scope_type == 'COMPANY' and not scope_id:
            scope_id = target_company
        
        # Require scope_id for all scope types
        if not scope_id:
            return {"data": None, "error": "scope_id is required for role assignment"}
        
        # Validate role_id is provided
        role_id = role_data.get('role_id')
        if not role_id:
            return {"data": None, "error": "role_id is required"}
        
        # Permission check: company admins only
        has_perm = await check_user_permission(requesting_user_id, 'company_admin')
        has_access = await check_company_access(requesting_user_id, str(target_company))
        
        if not has_perm or not has_access:
            return {
                "data": None,
                "error": "Permission denied: Only company admins can assign roles"
            }

        # Never grant a role above the requester's own level (DEVELOPER: developers only).
        # Covers both a new assignment and the reactivation of an inactive one below.
        from .role_grant_guard import can_grant_role
        grant_ok, grant_err = await can_grant_role(requesting_user_id, role_id, target_user_id)
        if not grant_ok:
            return {"data": None, "error": grant_err}
        
        # Build assignment object
        assignment = {
            "user_id": target_user_id,
            "role_id": role_id,
            "scope_type": scope_type,
            "scope_id": scope_id,
            "assigned_by": requesting_user_id,
            "expires_at": role_data.get('expires_at'),
            "notes": role_data.get('notes'),
            # Preserve DB default behavior and avoid inserting NULL for active flag.
            "is_active": role_data.get('is_active') if role_data.get('is_active') is not None else True
        }
        
        # Check for existing inactive assignment with same user+role+scope (to reactivate instead of duplicating)
        existing = service_supabase.table('user_role_assignments').select('user_role_assignment_id').eq(
            'user_id', target_user_id
        ).eq('role_id', role_id).eq('scope_id', scope_id).eq('is_active', False).execute()
        if existing.data:
            # Reactivate the existing inactive assignment instead of inserting a duplicate
            resp = service_supabase.table('user_role_assignments').update({'is_active': True, 'assigned_by': requesting_user_id}).eq(
                'user_role_assignment_id', existing.data[0]['user_role_assignment_id']
            ).execute()
        else:
            resp = service_supabase.table('user_role_assignments').insert(assignment).execute()

        try:
            from utils.redis_client import invalidate_employees_bootstrap_cache, invalidate_user_caches, redis_client
            from security.rebac import invalidate_user_security_cache
            invalidate_employees_bootstrap_cache(target_company)
            invalidate_user_caches(target_user_id)
            redis_client.delete(f"user_max_role_level:{target_user_id}")
            invalidate_user_security_cache(target_company, target_user_id)
        except Exception as cache_err:
            print(f"[assign_user_role] Cache invalidation warning: {cache_err}")

        return {"data": resp.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}
 

async def get_user_roles(
    requesting_user_id: str,
    target_user_id: str
) -> Dict[str, Any]:
    """
    Fetch all active role assignments for a user.
    Returns assignments with joined role details.
    
    Permission: self OR manager+ in same company.
    """
    try:
        service_supabase = get_service_supabase_client()
        is_self = requesting_user_id == target_user_id
        
        if not is_self:
            # Get target user's company
            target_resp = service_supabase.table('users').select('company_id').eq(
                'user_id', target_user_id
            ).single().execute()
            
            if not target_resp.data:
                return {"data": None, "error": "User not found"}
            
            # Permission check
            has_perm = await check_user_permission(requesting_user_id, 'manager')
            has_access = await check_company_access(
                requesting_user_id,
                target_resp.data['company_id']
            )
            
            if not has_perm or not has_access:
                return {"data": None, "error": "Permission denied"}
        
        # Fetch active role assignments with role details
        resp = service_supabase.table('user_role_assignments').select(
            '*, role:roles(*)'
        ).eq('user_id', target_user_id).execute()

        # Backward compatibility: treat NULL is_active as active for legacy rows.
        active_assignments = [
            a for a in (resp.data or [])
            if a.get('is_active') is not False
        ]

        return {"data": active_assignments, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}


async def get_all_role_assignments(
    requesting_user_id: str,
    company_id: str,
    include_inactive: bool = False
) -> Dict[str, Any]:
    """
    Fetch all role assignments for a company.
    Optionally include inactive assignments.
    
    Permission: manager+ in the company.
    """
    try:
        service_supabase = get_service_supabase_client()
        # Permission check
        has_perm = await check_user_permission(requesting_user_id, 'manager')
        has_access = await check_company_access(requesting_user_id, company_id)
        
        if not has_perm or not has_access:
            return {
                "data": None,
                "error": "Permission denied: Only managers can view all role assignments"
            }
        
        # Build query - get assignments for users in this company
        query = service_supabase.table('user_role_assignments').select(
            '*, role:roles(*), user:users!user_id(user_id, name, email, company_id)'
        )
        
        resp = query.execute()
        
        # Filter to only include users from the requesting company
        if resp.data:
            filtered = [
                assignment for assignment in resp.data
                if assignment.get('user', {}).get('company_id') == company_id
            ]

            if not include_inactive:
                filtered = [a for a in filtered if a.get('is_active') is not False]

            return {"data": filtered, "error": None}
        
        return {"data": [], "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}


def _parse_expiry(value):
    """Parse once to a timezone-aware UTC datetime. Naive values are taken as UTC. Raises ValueError."""
    from datetime import datetime, timezone

    dt = datetime.fromisoformat(str(value).strip().replace('Z', '+00:00'))
    return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)


def _expiry_is_extended(new_value, old_value) -> bool:
    """
    True when an expires_at change keeps the role alive longer (a later date, or no expiry at all).
    `new_value` must already be canonical (None or an aware UTC datetime). An unparseable stored value
    counts as an extension (fail closed). Setting an earlier expiry is not an extension.
    """
    if new_value is None:
        return old_value is not None          # clearing an existing expiry extends; None -> None does not
    if old_value is None:
        return False                          # adding an expiry to a never-expiring grant shortens it
    try:
        return new_value > _parse_expiry(old_value)
    except Exception:
        return True


async def update_role_assignment(
    requesting_user_id: str,
    assignment_id: str,
    updates: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Update an existing role assignment.
    Allowed fields: expires_at, notes, is_active
    
    Permission: company_admin+ in the same company as the assigned user.
    """
    try:
        service_supabase = get_service_supabase_client()
        # Get the assignment to find the target user_id
        assignment_resp = service_supabase.table('user_role_assignments').select(
            '*'
        ).eq('user_role_assignment_id', assignment_id).single().execute()
        
        if not assignment_resp.data:
            return {"data": None, "error": "Role assignment not found"}
        
        # Look up the user's company directly (avoids fragile join format)
        target_user_id = assignment_resp.data.get('user_id')
        user_resp = service_supabase.table('users').select('company_id').eq('user_id', target_user_id).single().execute()
        user_company = user_resp.data.get('company_id') if user_resp.data else None
        
        # Permission check
        has_perm = await check_user_permission(requesting_user_id, 'company_admin')
        has_access = await check_company_access(requesting_user_id, user_company)
        
        if not has_perm or not has_access:
            return {
                "data": None,
                "error": "Permission denied: Only company admins can update role assignments"
            }
        
        # Only allow updating specific fields
        allowed_fields = {'expires_at', 'notes', 'is_active'}
        filtered_updates = {
            k: v for k, v in updates.items() if k in allowed_fields
        }
        
        if not filtered_updates:
            return {"data": None, "error": "No valid fields to update"}

        # Reactivating an assignment is a grant: apply the same role-level rules.
        # Fail closed: is_active must be a real boolean (a string/int like "true"/1 must not skip the
        # gate and still be coerced to true by the database); only an explicit False skips the guard.
        needs_grant_check = False
        if 'is_active' in filtered_updates:
            if not isinstance(filtered_updates['is_active'], bool):
                return {"data": None, "error": "is_active must be a boolean"}
            needs_grant_check = filtered_updates['is_active']
        # Extending (or removing) the expiry also prolongs the role, so it is a grant too.
        # Parse once and write that same canonical UTC value, so the value we compared is exactly
        # the value the database stores (no parser differences between Python and Postgres).
        if 'expires_at' in filtered_updates:
            raw_expiry = filtered_updates['expires_at']
            if raw_expiry is None or (isinstance(raw_expiry, str) and raw_expiry.strip() == ''):
                canonical_expiry = None
            else:
                try:
                    canonical_expiry = _parse_expiry(raw_expiry)
                except Exception:
                    return {"data": None, "error": "expires_at must be an ISO-8601 timestamp"}
            if _expiry_is_extended(canonical_expiry, assignment_resp.data.get('expires_at')):
                needs_grant_check = True
            filtered_updates['expires_at'] = canonical_expiry.isoformat() if canonical_expiry else None
        if needs_grant_check:
            from .role_grant_guard import can_grant_role, same_or_invalid_user
            if same_or_invalid_user(target_user_id, requesting_user_id):
                return {"data": None, "error": "Permission denied: you cannot extend or reactivate your own role assignment"}
            grant_ok, grant_err = await can_grant_role(
                requesting_user_id, assignment_resp.data.get('role_id'), target_user_id
            )
            if not grant_ok:
                return {"data": None, "error": grant_err}
        
        # Update the assignment
        resp = service_supabase.table('user_role_assignments').update(
            filtered_updates
        ).eq('user_role_assignment_id', assignment_id).execute()

        try:
            from utils.redis_client import invalidate_employees_bootstrap_cache, invalidate_user_caches, redis_client
            from security.rebac import invalidate_user_security_cache
            if user_company:
                invalidate_employees_bootstrap_cache(user_company)
            if target_user_id:
                invalidate_user_caches(target_user_id)
                redis_client.delete(f"user_max_role_level:{target_user_id}")
                invalidate_user_security_cache(user_company, target_user_id)
        except Exception as cache_err:
            print(f"[update_role_assignment] Cache invalidation warning: {cache_err}")
        
        return {"data": resp.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}


async def revoke_role_assignment(
    requesting_user_id: str,
    assignment_id: str
) -> Dict[str, Any]:
    """
    Revoke a role assignment (soft delete by setting is_active = false).
    
    Permission: company_admin+ in the same company as the assigned user.
    """
    try:
        service_supabase = get_service_supabase_client()
        # Get the assignment to find the target user_id
        assignment_resp = service_supabase.table('user_role_assignments').select(
            '*'
        ).eq('user_role_assignment_id', assignment_id).single().execute()
        
        if not assignment_resp.data:
            return {"data": None, "error": "Role assignment not found"}
        
        # Look up the user's company directly (avoids fragile join format)
        target_user_id = assignment_resp.data.get('user_id')
        user_resp = service_supabase.table('users').select('company_id').eq('user_id', target_user_id).single().execute()
        user_company = user_resp.data.get('company_id') if user_resp.data else None
        
        # Permission check
        has_perm = await check_user_permission(requesting_user_id, 'company_admin')
        has_access = await check_company_access(requesting_user_id, user_company)
        
        if not has_perm or not has_access:
            return {
                "data": None,
                "error": "Permission denied: Only company admins can revoke role assignments"
            }
        
        # Soft delete by setting is_active to false
        resp = service_supabase.table('user_role_assignments').update(
            {"is_active": False}
        ).eq('user_role_assignment_id', assignment_id).execute()

        try:
            from utils.redis_client import invalidate_employees_bootstrap_cache, invalidate_user_caches, redis_client
            from security.rebac import invalidate_user_security_cache
            if user_company:
                invalidate_employees_bootstrap_cache(user_company)
            if target_user_id:
                invalidate_user_caches(target_user_id)
                redis_client.delete(f"user_max_role_level:{target_user_id}")
                invalidate_user_security_cache(user_company, target_user_id)
        except Exception as cache_err:
            print(f"[revoke_role_assignment] Cache invalidation warning: {cache_err}")

        return {"data": resp.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}
