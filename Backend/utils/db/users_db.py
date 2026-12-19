from typing import Dict, Any, Optional
from datetime import datetime, timezone
import bcrypt
from ..supabase_client import supabase
from ..auth_bridge import get_service_supabase_client
from .permissions import check_user_permission, check_company_access
import os

# Default password for new users (from environment with fallback)
DEFAULT_PASSWORD = os.getenv("DEFAULT_PASSWORD")

_SECRET_USER_COLUMNS = ("password",)


def _strip_secrets(data):
    """Never return stored credentials (the password hash) to an API caller: a row, or a list of rows."""
    rows = data if isinstance(data, list) else [data]
    for row in rows:
        if isinstance(row, dict):
            for col in _SECRET_USER_COLUMNS:
                row.pop(col, None)
    return data


# user columns whose change must invalidate cached identities immediately (see utils/claims_version.py)
_SECURITY_USER_FIELDS = {"is_active", "company_id", "email", "employment_status", "firebase_uid", "phone"}

# ==================== USER/EMPLOYEE OPERATIONS ====================

import re

def normalize_phone(phone: str) -> str:
    if not phone:
        return ""

    raw = str(phone).strip()
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""

    # Explicit E.164 international format: preserve caller's country code
    if raw.startswith("+"):
        return f"+{digits}"

    # 07404336860
    if digits.startswith("0") and len(digits) == 11:
        digits = digits[1:]

    # 7404336860
    if len(digits) == 10:
        return f"+91{digits}"

    # 917404336860
    if digits.startswith("91") and len(digits) == 12:
        return f"+{digits}"

    # fallback
    return f"+{digits}"

async def record_login_in_db(user_id: str) -> Dict[str, Any]:
    """
    Update last_login timestamp and increment login_count for a user.
    """
    try:
        service_client = get_service_supabase_client()
        user_resp = service_client.table("users").select("login_count").eq("user_id", user_id).limit(1).execute()
        rows = user_resp.data if hasattr(user_resp, 'data') else []
        current_count = int(rows[0].get("login_count") or 0) if rows else 0
        
        now_iso = datetime.now(timezone.utc).isoformat()
        new_count = current_count + 1
        
        service_client.table("users").update({
            "last_login": now_iso,
            "login_count": new_count,
            "updated_at": now_iso
        }).eq("user_id", user_id).execute()

        # Lifecycle Trigger: User Onboarding (First Login)
        if new_count == 1:
            try:
                import asyncio
                from utils.notifications.workflow_engine import WorkflowEngine
                asyncio.create_task(
                    WorkflowEngine.trigger_lifecycle(
                        trigger_lifecycle="USER_WELCOME",
                        user_id=user_id,
                        payload={"login_count": 1, "is_first_login": True},
                    )
                )
            except Exception as wfe:
                print(f"[record_login_in_db] Failed to trigger USER_WELCOME workflow: {wfe}")
        
        return {"data": {"last_login": now_iso, "login_count": new_count}, "error": None}
    except Exception as e:
        print(f"[record_login_in_db] Exception for {user_id}: {e}")
        return {"data": None, "error": str(e)}


async def get_user_by_email(requesting_user_id: Optional[str], email: str, auth_claims: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Return user by email. If requesting_user_id is None, allow lookup for auth bootstrap.
    """
    try:
        query_client = get_service_supabase_client()
        if auth_claims:
            token_email = (auth_claims.get("email") or "").strip().lower()
            requested_email = (email or "").strip().lower()
            if token_email and requested_email and token_email != requested_email:
                return {"data": None, "error": "Permission denied"}

        # Use select + limit(1) instead of .single() to avoid APIError on 0 rows
        resp = (
            query_client
            .table('users')
            .select(
                'user_id, company_id, name, email, phone, position, hire_date, '
                'employment_status, function_id, sub_function_id, manager_id, avatar_url, '
                'last_login, login_count, is_active, created_at, updated_at'
            )
            .eq('email', email)
            .limit(1)
            .execute()
        )
        rows = resp.data if hasattr(resp, 'data') else []
        user = rows[0] if rows else None
        if not user:
            print(f"[get_user_by_email] No user found for email: {email}")
            return {"data": None, "error": "User not found"}
        
        # Enrich user with company subscription data
        company_id = user.get("company_id")

        if company_id:
            company_resp = query_client.table("companies") \
            .select("""
                company_id,
                name,
                company_logo,
                subscription_tier,
                subscription_addons
            """) \
            .eq("company_id", company_id) \
            .limit(1) \
            .execute()

            company_rows = company_resp.data if hasattr(company_resp, "data") else []

            if company_rows:
                company = company_rows[0]

                user["company_name"] = company.get("name")
                user["company_logo"] = company.get("company_logo")

                user["subscription_tier"] = company.get("subscription_tier")
                user["subscription_addons"] = company.get("subscription_addons", [])
        # Strip sensitive fields before returning.
        user.pop('password', None)
        return {"data": user, "error": None}
    except Exception as e:
        print(f"[get_user_by_email] Exception for {email}: {e}")
        return {"data": None, "error": str(e)}


async def get_user_by_phone(requesting_user_id: Optional[str], phone: str, auth_claims: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Return user by phone. If requesting_user_id is None, allow lookup for auth bootstrap.
    """
    try:
        query_client = get_service_supabase_client()

        # Strict single-indexed E.164 lookup for maximum performance
        normalized_phone = normalize_phone(phone)

        resp = (
            query_client
            .table("users")
            .select("user_id, email, name, company_id, manager_id, position, phone, avatar_url, employment_status, hire_date, last_login, login_count, is_active, created_at, updated_at, title_id, function_id, sub_function_id, ready_status, email_unsubscribed, unsubscribed_at, firebase_uid, fcm_token")
            .eq("phone", normalized_phone)
            .limit(1)
            .execute()
        )
        rows = resp.data if hasattr(resp, 'data') else []

        user = rows[0] if rows else None
        if auth_claims and user and requesting_user_id and str(user.get("user_id")) != str(requesting_user_id):
            return {"data": None, "error": "Permission denied"}
        if not user:
            print(f"[get_user_by_phone] No user found for phone: {phone}")
            return {"data": None, "error": "User not found"}
                # Enrich user with company subscription data
        company_id = user.get("company_id")

        if company_id:
            company_resp = (
                query_client.table("companies")
                .select("""
                    company_id,
                    name,
                    company_logo,
                    subscription_tier,
                    subscription_addons
                """)
                .eq("company_id", company_id)
                .limit(1)
                .execute()
            )

            company_rows = company_resp.data if hasattr(company_resp, "data") else []

            if company_rows:
                company = company_rows[0]

                user["company_name"] = company.get("name")
                user["company_logo"] = company.get("company_logo")
                user["subscription_tier"] = company.get("subscription_tier")
                user["subscription_addons"] = company.get("subscription_addons", [])
        # Strip sensitive fields before returning.
        user.pop('password', None)
        return {"data": user, "error": None}
    except Exception as e:
        print(f"[get_user_by_number] Exception for {phone}: {e}")
        return {"data": None, "error": str(e)}

async def get_user_by_id(requesting_user_id: str, target_user_id: str) -> Dict[str, Any]:
    """
    Return single user. Permission: self OR manager+ in same company.
    """
    try:
        service_client = get_service_supabase_client()
        resp = (
            service_client
            .table('users')
            .select(
                'user_id, company_id, name, email, phone, position, hire_date, '
                'employment_status, function_id, sub_function_id, manager_id, avatar_url, '
                'last_login, login_count, is_active, created_at, updated_at'
            )
            .eq('user_id', target_user_id)
            .single()
            .execute()
        )
        if not resp.data:
            return {"data": None, "error": "User not found"}
        user = resp.data
        is_self = requesting_user_id == target_user_id
        if not is_self:
            has_perm = await check_user_permission(requesting_user_id, 'manager')
            has_access = await check_company_access(requesting_user_id, user.get('company_id'))
            if not has_perm or not has_access:
                return {"data": None, "error": "Permission denied"}
        company_id = user.get("company_id")

        if company_id:
            company_resp = (
                service_client
                .table("companies")
                .select("subscription_tier, subscription_addons")
                .eq("company_id", company_id)
                .limit(1)
                .execute()
            )

            company_rows = company_resp.data if hasattr(company_resp, "data") else []

            if company_rows:
                company = company_rows[0]

                user["subscription_tier"] = company.get("subscription_tier")
                user["subscription_addons"] = company.get("subscription_addons", [])
        user.pop('password', None)
        return {"data": user, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}

async def get_users_by_company(
    requesting_user_id: str,
    company_id: str,
    auth_claims: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Fetch all users for a company.
    Permission: User must be manager+ in the same company.
    """
    # Check permissions
    has_permission = await check_user_permission(requesting_user_id, 'manager')
    has_access = await check_company_access(requesting_user_id, company_id)
    
    if not has_permission or not has_access:
        return {
            "data": None,
            "error": "Permission denied: Insufficient privileges or company mismatch"
        }
    
    try:
        query_client = get_service_supabase_client()

        response = query_client.table('users').select(
            '''
            user_id,
            company_id,
            name,
            email,
            phone,
            position,
            hire_date,
            employment_status,
            function_id,
            sub_function_id,
            cost_center,
            sub_unit,
            employee_code,
            is_active,
            created_at
            '''
        ).eq('company_id', company_id).eq('is_active', True).order('name').execute()

        users = response.data or []
        if users:
            user_ids = [u.get('user_id') for u in users if u.get('user_id')]
            if user_ids:
                role_resp = query_client.table('user_role_assignments').select(
                    'user_id, is_active, role:roles(name, display_name, level)'
                ).in_('user_id', user_ids).execute()
                assignments = role_resp.data or []

                active_assignments_by_user: Dict[str, List[Dict[str, Any]]] = {}
                for assignment in assignments:
                    if assignment.get('is_active') is False:
                        continue
                    user_id = assignment.get('user_id')
                    if not user_id:
                        continue
                    active_assignments_by_user.setdefault(user_id, []).append(assignment)

                for user in users:
                    user_id = user.get('user_id')
                    user_assignments = active_assignments_by_user.get(user_id, [])
                    if user_assignments:
                        # Prefer the highest-level active role for display purposes.
                        sorted_roles = sorted(
                            (a.get('role') or {} for a in user_assignments),
                            key=lambda r: r.get('level', 0),
                            reverse=True
                        )
                        top_role = sorted_roles[0] if sorted_roles else None
                        if top_role:
                            user['role'] = {
                                'name': top_role.get('name'),
                                'display_name': top_role.get('display_name') or top_role.get('name'),
                                'level': top_role.get('level')
                            }
        return {"data": users, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}

def format_user_friendly_db_error(error: Any) -> str:
    """Convert raw database or PostgREST exceptions into clean, human-readable error messages."""
    msg = ""
    code = ""
    details = ""
    
    if hasattr(error, "message"):
        msg = str(getattr(error, "message", ""))
    if hasattr(error, "code"):
        code = str(getattr(error, "code", ""))
    if hasattr(error, "details"):
        details = str(getattr(error, "details", ""))

    err_str = str(error)
    
    # Try parsing stringified dict e.g. "{'message': '...', 'code': '23505', ...}"
    if not msg and err_str.strip().startswith("{") and err_str.strip().endswith("}"):
        try:
            import ast
            parsed = ast.literal_eval(err_str.strip())
            if isinstance(parsed, dict):
                msg = str(parsed.get("message", ""))
                code = str(parsed.get("code", ""))
                details = str(parsed.get("details", ""))
        except Exception:
            pass

    combined = f"{err_str} {msg} {details} {code}".lower()

    # Unique constraint (23505)
    if "users_email_key" in combined or ("email" in combined and ("already exists" in combined or "23505" in combined or "duplicate key" in combined)):
        return "An account with this email already exists."
    if "users_phone_key" in combined or ("phone" in combined and ("already exists" in combined or "23505" in combined or "duplicate key" in combined)):
        return "An account with this phone number already exists."
    if "23505" in combined or "duplicate key" in combined:
        return "A user with these details already exists."

    # Foreign key (23503)
    if "23503" in combined or "foreign key" in combined:
        if "company" in combined:
            return "The selected company does not exist."
        if "function" in combined or "department" in combined:
            return "The selected function or department does not exist."
        return "Referenced department, function, or company record not found."

    # Not null (23502)
    if "23502" in combined or "not-null" in combined:
        return "One or more required fields are missing."

    # If postgrest message is clean text, return message or details
    if details and not details.startswith("{"):
        return details
    if msg and not msg.startswith("{"):
        return msg

    return err_str


async def create_user(
    requesting_user_id: str,
    user_data: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Create a new user.
    Permission: Must be company_admin+ in the same company.
    """
    company_id = user_data.get('company_id')
    service_client = get_service_supabase_client()
    
    if not company_id:
        return {"data": None, "error": "company_id is required"}
    
    has_permission = await check_user_permission(requesting_user_id, 'company_admin')
    has_access = await check_company_access(requesting_user_id, company_id)
    
    if not has_permission or not has_access:
        return {
            "data": None,
            "error": "Permission denied: Only company admins can create users"
        }
    
    try:
        email = user_data.get('email', '').lower().strip()

        # Check for an existing inactive user with the same email in this company
        if email:
            existing_resp = (
                service_client
                .table('users')
                .select('user_id, email, company_id, is_active')
                .ilike('email', email)
                .eq('company_id', company_id)
                .eq('is_active', False)
                .execute()
            )
            existing_data = existing_resp.data[0] if existing_resp.data else None

            if existing_data:
                # Reactivate the existing user and apply any new fields from user_data
                reactivation_fields = {
                    **{k: v for k, v in user_data.items()
                       # 'password' is plaintext here (only the insert path hashes it): a reactivated user keeps
                       # their existing credential, never a plaintext one written into the row.
                       if k not in ('user_id', 'company_id', 'email', 'created_at', 'password')},
                    'is_active': True,
                    'employment_status': user_data.get('employment_status', 'ACTIVE'),
                }
                resp = service_client.table('users').update(reactivation_fields).eq(
                    'user_id', existing_data['user_id']
                ).execute()

                from utils.claims_version import bump_user
                bump_user(existing_data['user_id'])

                try:
                    from utils.redis_client import (
                        invalidate_employees_bootstrap_cache,
                        invalidate_user_caches,
                        invalidate_company_caches,
                    )
                    invalidate_employees_bootstrap_cache(company_id)
                    invalidate_user_caches(existing_data['user_id'])
                    invalidate_company_caches(company_id)
                except Exception as cache_err:
                    print(f"[create_user/reactivate] Cache invalidation warning: {cache_err}")

                return {"data": _strip_secrets(resp.data), "error": None, "reactivated": True}

        # Hash password if provided or fall back to DEFAULT_PASSWORD from env
        raw_password = user_data.get('password') or DEFAULT_PASSWORD
        if raw_password:
            hashed_password = bcrypt.hashpw(
                raw_password.encode('utf-8'),
                bcrypt.gensalt()
            ).decode('utf-8')
            user_data['password'] = hashed_password

        response = service_client.table("users").insert(user_data).execute()

        # ------------------------------
        # Auto-create default learning style
        # ------------------------------
        if response.data:
            created_user = response.data[0]
            company_id = created_user.get("company_id")

            company_resp = (
                service_client
                .table("companies")
                .select("learning_style")
                .eq("company_id", company_id)
                .maybe_single()
                .execute()
            )

            company = company_resp.data or {}

            # Company does NOT use learning styles
            if company.get("learning_style") is False:

                service_client.table("employee_learning_style").insert({
                    "user_id": created_user["user_id"],
                    "answers": {},
                    "learning_style": "default",
                    "gpt_analysis": None,
                }).execute()

        try:
            from utils.redis_client import (
                invalidate_employees_bootstrap_cache,
                invalidate_company_caches,
            )
            invalidate_employees_bootstrap_cache(company_id)
            invalidate_company_caches(company_id)
        except Exception as cache_err:
            print(f"[create_user] Cache invalidation warning: {cache_err}")

        return {"data": _strip_secrets(response.data), "error": None}

    except Exception as e:
        import traceback
        traceback.print_exc()
        friendly_error = format_user_friendly_db_error(e)
        return {"data": None, "error": friendly_error}



async def create_user_signup(
    user_data: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Create a new user.
    Permission: Must be company_admin+ in the same company.
    """
    company_id = user_data.get('company_id')
    
    if not company_id:
        return {"data": None, "error": "company_id is required"}
    
   
    
    try:
        email = user_data.get('email', '').lower().strip()

        # Check for an existing inactive user with the same email in this company
        if email:
            existing_resp = (
                supabase
                .table('users')
                .select('user_id, email, company_id, is_active')
                .ilike('email', email)
                .eq('company_id', company_id)
                .eq('is_active', False)
                .maybe_single()
                .execute()
            )
            # existing_data = existing_resp.data[0] if existing_resp.data else None

            # if existing_data:
            #     # # Reactivate the existing user and apply any new fields from user_data
            #     # reactivation_fields = {
            #     #     **{k: v for k, v in user_data.items()
            #     #        if k not in ('user_id', 'company_id', 'email', 'created_at')},
            #     #     'is_active': True,
            #     #     'employment_status': user_data.get('employment_status', 'ACTIVE'),
            #     # }
            #     # resp = supabase.table('users').update(reactivation_fields).eq(
            #     #     'user_id', existing_data['user_id']
            #     # ).execute()
            #     # return {"data": resp.data, "error": None, "reactivated": True}
            #     return {"data": None, "error": "An account with this email already exists. Please contact your administrator to reactivate your account if you believe this is an error."}

        # Hash password if provided or fall back to DEFAULT_PASSWORD from env
        raw_password = user_data.get('password') or DEFAULT_PASSWORD
        if raw_password:
            hashed_password = bcrypt.hashpw(
                raw_password.encode('utf-8'),
                bcrypt.gensalt()
            ).decode('utf-8')
            user_data['password'] = hashed_password

        response = supabase.table('users').insert(user_data).execute()
        return {"data": response.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}



async def update_user(
    requesting_user_id: str,
    target_user_id: str,
    updates: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Update an existing user.
    Permission: company_admin+ OR the user updating themselves (limited fields).
    """
    try:
        db = get_service_supabase_client()

        self_editable_fields = {'name', 'email', 'phone', 'position', 'profile_picture', 'avatar_url'}
        is_self_update = requesting_user_id == target_user_id

        if is_self_update and set(updates.keys()).issubset(self_editable_fields):
            # Fast path: a self-edit of ordinary fields is allowed for every role, so skip the
            # target lookup and the admin check (2 sequential DB round trips). The company id
            # for cache invalidation is read from the updated row below.
            target_company = None
        else:
            # Get target user's company without raising on 0 rows.
            target_user = db.table('users').select('company_id').eq(
                'user_id', target_user_id
            ).maybe_single().execute()

            if not target_user.data:
                return {"data": None, "error": "User not found"}

            target_company = target_user.data.get('company_id')

            # Check if requesting user is an admin
            is_admin = await check_user_permission(requesting_user_id, 'company_admin')

            if is_self_update and not is_admin:
                # Non-admin users can only update certain fields for themselves
                return {
                    "data": None,
                    "error": "Can only update name, email, phone, position, profile_picture, avatar_url for yourself"
                }
            elif not is_self_update:
                # Updating someone else - must be company_admin in same company
                has_access = await check_company_access(requesting_user_id, target_company)

                if not is_admin or not has_access:
                    return {
                        "data": None,
                        "error": "Permission denied: Only company admins can update other users"
                    }
            # If is_self_update and is_admin, allow all fields (no restrictions)

        response = db.table('users').update(updates).eq(
            'user_id', target_user_id
        ).execute()

        updated = response.data[0] if isinstance(response.data, list) and response.data else response.data
        if not updated:
            return {"data": None, "error": "User not found or no changes applied"}

        if target_company is None and isinstance(updated, dict):
            target_company = updated.get('company_id')

        # Security-relevant change (status, tenant, identity fields): make every worker re-read this user
        # on their next request instead of serving a cached identity. Issued after the write committed.
        if _SECURITY_USER_FIELDS.intersection(updates.keys()):
            from utils.claims_version import bump_user
            bump_user(target_user_id)

        try:
            from utils.redis_client import (
                invalidate_employees_bootstrap_cache,
                invalidate_user_caches,
                invalidate_company_caches,
            )
            from security.rebac import invalidate_company_security_cache
            invalidate_employees_bootstrap_cache(target_company)
            invalidate_user_caches(target_user_id)
            invalidate_company_caches(target_company)
            if target_company:
                invalidate_company_security_cache(str(target_company))
        except Exception as cache_err:
            print(f"[update_user] Cache invalidation warning: {cache_err}")

        return {"data": _strip_secrets(updated), "error": None}
    except Exception as e:
        return {"data": None, "error": format_user_friendly_db_error(e)}

async def delete_user(
    requesting_user_id: str,
    target_user_id: str
) -> Dict[str, Any]:
    """
    Delete a user (soft delete by setting employment_status = 'terminated').
    Permission: Must be company_admin+ in the same company.
    """
    service_client = get_service_supabase_client()
    try:
        # Get target user's company
        target_user = service_client.table('users').select('company_id').eq(
            'user_id', target_user_id
        ).maybe_single().execute()

        if not target_user.data:
            return {"data": None, "error": "User not found"}

        target_company = target_user.data['company_id']

        has_permission = await check_user_permission(requesting_user_id, 'company_admin')
        has_access = await check_company_access(requesting_user_id, target_company)

        if not has_permission or not has_access:
            return {
                "data": None,
                "error": "Permission denied: Only company admins can delete users"
            }

        # Deactivate all role assignments for the user first
        service_client.table('user_role_assignments').update({'is_active': False}).eq(
            'user_id', target_user_id
        ).execute()

        # Soft delete: mark user inactive instead of removing the row
        response = service_client.table('users').update({
            'is_active': False,
            'employment_status': 'INACTIVE'
        }).eq('user_id', target_user_id).execute()

        # Deactivation must take effect on the very next request, on every worker.
        from utils.claims_version import bump_user
        bump_user(target_user_id)

        # Opt-in (AUTH_REVOKE_TOKENS_ON_DEACTIVATE): also end their device sessions and revoke Firebase refresh
        # tokens so they cannot mint a fresh ID token. Off thread: it makes network calls.
        try:
            from utils.firebase_claims import revoke_enabled, revoke_user_sessions
            if revoke_enabled():
                import threading
                threading.Thread(target=revoke_user_sessions, args=(str(target_user_id),), daemon=True).start()
        except Exception as revoke_exc:
            print(f"[delete_user] session revocation warning: {revoke_exc}")

        # Invalidate employee bootstrap, user, and company caches immediately
        try:
            from utils.redis_client import (
                invalidate_employees_bootstrap_cache,
                invalidate_user_caches,
                invalidate_company_caches,
            )
            from security.rebac import invalidate_company_security_cache
            invalidate_employees_bootstrap_cache(target_company)
            invalidate_user_caches(target_user_id)
            invalidate_company_caches(target_company)
            if target_company:
                invalidate_company_security_cache(str(target_company))
        except Exception as cache_err:
            print(f"[delete_user] Cache invalidation warning: {cache_err}")

        return {"data": response.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}

async def get_users_by_filter(filters: dict, company_id: Optional[str] = None):
    try:
        service_client = get_service_supabase_client()
        query = service_client.table("users").select(
            'user_id, company_id, name, email, phone, position, hire_date, '
            'employment_status, function_id, sub_function_id, manager_id, avatar_url, '
            'is_active, created_at, updated_at'
        )

        effective_company_id = company_id or filters.get("company_id")
        if effective_company_id:
            query = query.eq("company_id", str(effective_company_id))

        if "function_id" in filters:
            query = query.eq("function_id", filters["function_id"])
        if "sub_function_id" in filters:
            query = query.eq("sub_function_id", filters["sub_function_id"])
        if "title_id" in filters:
            query = query.eq("title_id", filters["title_id"])
        if "is_active" in filters:
            query = query.eq("is_active", filters["is_active"])
        if "employment_status" in filters:
            query = query.eq("employment_status", filters["employment_status"])

        result = query.execute()
        return {"data": result.data, "error": None}
    except Exception as e:
        return {"data": None, "error": str(e)}

# async def bulk_create_user(
#     users:list[dict]
# ):