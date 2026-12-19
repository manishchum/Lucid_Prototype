from fastapi import APIRouter, Depends, File, HTTPException, Header, Query, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, EmailStr
from typing import Optional, List
from utils.audit_logger import log_audit_event
from utils.avatars import MAX_AVATAR_BYTES, delete_avatar_file, sniff_image_type, upload_avatar
from utils.logging import mask_email

from utils.db.users_db import (
    get_user_by_email,
    get_user_by_phone,
    get_users_by_company,
    get_user_by_id,
    create_user,
    create_user_signup,
    update_user,
    delete_user,
    get_users_by_filter,
    DEFAULT_PASSWORD,
    normalize_phone,
    record_login_in_db,
)
from utils.db.companies_db import get_company_by_id, resolve_company_platform_type

from utils.db.roles_db import (
    assign_user_role,
    get_user_roles
)
from utils.auth import (
    RequestAuth,
    get_request_auth_optional,
    get_request_auth_required,
    get_effective_company_id,
)
from utils.firebase_provisioning import ensure_firebase_user, ensure_firebase_user_with_status
from utils import password_policy
from utils.welcome_notifications import send_welcome_email
from utils.act_as import forbid_credentials_under_act_as
from utils.supabase_client import supabase
from utils.auth_bridge import get_service_supabase_client

router = APIRouter(prefix="/api/users", tags=["users"])


def _extract_created_user_row(created_payload):
    if isinstance(created_payload, list):
        return created_payload[0] if created_payload else None
    if isinstance(created_payload, dict):
        return created_payload
    return None


def _ensure_firebase_and_persist_uid(created_payload, request_password: Optional[str], status_out: Optional[dict] = None):
    created_user = _extract_created_user_row(created_payload)
    if not created_user:
        raise HTTPException(status_code=500, detail="User row not returned from create flow")

    email = (created_user.get("email") or "").strip().lower()
    name = created_user.get("name")
    user_id = created_user.get("user_id")

    if not email or not user_id:
        raise HTTPException(status_code=500, detail="Created user row missing email or user_id")

    service_client = get_service_supabase_client()

    # A Firebase account that already exists for this email may only be attached to this user when it is already
    # linked to THIS user, or the provider says its email is verified. Anyone can register a Firebase account with
    # someone else's address in advance (and know its password); binding such an unverified, unlinked account to
    # the new app user would hand that person the user's account (pre-account hijacking).
    from utils.firebase_provisioning import get_existing_firebase_account
    existing_account = get_existing_firebase_account(email)
    if existing_account:
        existing_uid, existing_verified = existing_account
        try:
            mapped = service_client.table("user_firebase_uids").select("user_id").eq("firebase_uid", existing_uid).limit(1).execute().data or []
            legacy = service_client.table("users").select("user_id").eq("firebase_uid", existing_uid).eq("user_id", user_id).limit(1).execute().data or []
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Could not verify the existing account") from exc
        linked_to_this_user = (bool(mapped) and str(mapped[0].get("user_id")) == str(user_id)) or bool(legacy)
        if not (linked_to_this_user or existing_verified):
            raise HTTPException(
                status_code=409,
                detail="A sign-in account already exists for this email but is not verified or linked. "
                       "It must be resolved before this user can be created.",
            )

    plain_password = request_password or DEFAULT_PASSWORD
    firebase_uid, firebase_created = ensure_firebase_user_with_status(email, name, plain_password)
    if status_out is not None:
        status_out["firebase_created"] = firebase_created
        status_out["firebase_uid"] = firebase_uid

    # Never move an existing Firebase identity onto a different app user: if this Firebase account is already
    # linked to someone else, stop (the old upsert on firebase_uid silently rebound it).
    try:
        linked = (
            service_client.table("user_firebase_uids").select("user_id").eq("firebase_uid", firebase_uid).limit(1).execute().data
            or []
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Could not verify the account link") from exc
    if linked and str(linked[0].get("user_id")) != str(user_id):
        raise HTTPException(status_code=409, detail="This email already belongs to another account")

    try:
        update_res = (
            service_client
            .table("users")
            .update({"firebase_uid": firebase_uid})
            .eq("user_id", user_id)
            .execute()
        )
        # --------------------------------------------------
        # Ensure mapping table is populated for all users
        # --------------------------------------------------

        service_client.table(
            "user_firebase_uids"
        ).upsert(
            {
                "user_id": user_id,
                "firebase_uid": firebase_uid,
                "provider": "email"
            },
            on_conflict="firebase_uid"
        ).execute()
        updated_data = getattr(update_res, "data", None)
        if isinstance(updated_data, list) and updated_data:
            return updated_data
    except Exception as exc:
        print(f"[users] Failed to persist firebase_uid for {mask_email(email)}: {exc}")
        created_user["firebase_uid"] = firebase_uid
        return [created_user]

    # If update response does not return row data, preserve previous payload and enrich it for response consistency.
    created_user["firebase_uid"] = firebase_uid
    return [created_user]


async def _send_welcome_email(
    created_payload,
    custom_password: Optional[str] = None,
    one_time_expires_at=None,
    existing_account: bool = False,
) -> None:
    try:
        created_user = _extract_created_user_row(created_payload)
        if not created_user:
            return

        email = (created_user.get("email") or "").strip()
        if not email:
            return

        company_id = created_user.get("company_id")
        company_name = "your organization"
        platform_type = "web"
        if company_id:
            company_result = await get_company_by_id(None, company_id)
            company_data = company_result.get("data") or {}
            company_name = company_data.get("name") or company_name
            platform_type = resolve_company_platform_type(company_data)

        send_result = await send_welcome_email(
            recipient_email=email,
            recipient_name=created_user.get("name") or "",
            company_name=company_name,
            phone=created_user.get("phone"),
            platform_type=platform_type,
            default_password=custom_password or (None if (one_time_expires_at or existing_account) else DEFAULT_PASSWORD),
            one_time_expires_at=one_time_expires_at,
            existing_account=existing_account,
        )
        if not send_result.get("success"):
            print(f"[users] Welcome email failed for {mask_email(email)}: {send_result.get('error')}")
        else:
            print(f"[users] Welcome email sent successfully to {mask_email(email)}")
    except Exception as exc:
        print(f"[users] Exception while sending welcome email: {exc}")


class CreateUserRequest(BaseModel):
    email: EmailStr
    name: str
    company_id: str
    password: Optional[str] = None  # Optional - can be set later by user
    manager_id: Optional[str] = None
    position: Optional[str] = None
    phone: Optional[str] = None
    hire_date: Optional[str] = None  # Accept as string (YYYY-MM-DD format)
    title_id: Optional[str] = None
    function_id: Optional[str] = None
    sub_function_id: Optional[str] = None
    cost_center: Optional[str] = None
    sub_unit: Optional[str] = None
    employee_code: Optional[str] = None


class UpdateUserRequest(BaseModel):
    name: Optional[str] = None
    email: Optional[EmailStr] = None
    phone: Optional[str] = None
    position: Optional[str] = None
    manager_id: Optional[str] = None
    avatar_url: Optional[str] = None
    employment_status: Optional[str] = None
    title_id: Optional[str] = None
    function_id: Optional[str] = None
    sub_function_id: Optional[str] = None
    cost_center: Optional[str] = None
    sub_unit: Optional[str] = None
    employee_code: Optional[str] = None
    ready_status: Optional[bool] = None


class AssignRoleRequest(BaseModel):
    role_id: str
    scope_type: str
    scope_id: str
    expires_at: Optional[str] = None
    notes: Optional[str] = None


@router.get("/")
async def list_users_by_filter(
    function_id: Optional[str] = Query(None),
    sub_function_id: Optional[str] = Query(None),
    title_id: Optional[str] = Query(None),
    is_active: Optional[bool] = Query(None),
    employment_status: Optional[str] = Query(None),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id),
):
    """List users by filter criteria scoped strictly to the caller's company."""
    filters = {}
    if function_id:
        filters["function_id"] = function_id
    if sub_function_id:
        filters["sub_function_id"] = sub_function_id
    if title_id:
        filters["title_id"] = title_id
    if is_active is not None:
        filters["is_active"] = is_active
    if employment_status:
        filters["employment_status"] = employment_status

    result = await get_users_by_filter(filters, company_id=effective_company_id)
    if result.get("error"):
        raise HTTPException(status_code=500, detail=result["error"])
    users = result.get("data") or []
    
    return {
        "success": True,
        "data": {"users": users, "count": len(users)},
        "error": None
    }


@router.get("/company/{company_id}")
async def list_users(
    company_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id),
    status: Optional[str] = Query(None),
    function_id: Optional[str] = Query(None),
    sub_function_id: Optional[str] = Query(None)
):
    result = await get_users_by_company(auth_ctx.user_id, effective_company_id, auth_ctx.claims)
    if result["error"]:
        raise HTTPException(status_code=403, detail=result["error"])
    users = result["data"] or []
    if status:
        users = [u for u in users if u.get("employment_status") == status]
    if function_id:
        users = [u for u in users if u.get("function_id") == function_id]
    if sub_function_id:
        users = [u for u in users if u.get("sub_function_id") == sub_function_id]
    
    return {
        "success": True,
        "data": {"users": users or [], "count": len(users) if users else 0},
        "error": None
    }


@router.get("/{target_user_id}")
async def get_user(
    target_user_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    result = await get_user_by_id(auth_ctx.user_id, target_user_id)
    if result["error"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"user": result["data"]}




# @router.post("/signup")
# async def signup_endpoint(
#     request: CreateUserRequest
# ):
#     """Create a new user via signup endpoint (no auth required)."""
#     user_data = request.dict()
#     # NOTE: hash password before storing in production
#     result = await create_user_signup(user_data)
#     if result["error"]:
#         raise HTTPException(status_code=403, detail=result["error"])
#     result["data"] = _ensure_firebase_and_persist_uid(result.get("data"), request.password)
#     if not result.get("reactivated", False):
#         await _send_welcome_email(result.get("data"))
#     reactivated = result.get("reactivated", False)
#     return {
#         "success": True,
#         "data": {
#             "user": result["data"],
#             "reactivated": reactivated
#         },
#         "error": None
#     }


@router.post("/", dependencies=[Depends(forbid_credentials_under_act_as)])  # creating a user issues credentials
async def create_user_endpoint(
    request: CreateUserRequest,
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    """Create a new user (requires authentication and authorization)."""
    user_data = request.dict()
    one_time = password_policy.one_time_password_enabled()
    one_time_plain = None
    if one_time:
        # An administrator can no longer choose a user's password: the server issues a random one-time password.
        one_time_plain = password_policy.generate_one_time_password()
        user_data["password"] = one_time_plain
    # NOTE: hash password before storing in production
    if user_data.get("phone"):
        from utils.db.users_db import normalize_phone
        user_data["phone"] = normalize_phone(
            user_data["phone"]
        )
    result = await create_user(auth_ctx.user_id, user_data)
    if result["error"]:
        err_msg = str(result["error"])
        if "already exists" in err_msg.lower():
            raise HTTPException(status_code=409, detail=err_msg)
        if "permission" in err_msg.lower():
            raise HTTPException(status_code=403, detail=err_msg)
        raise HTTPException(status_code=400, detail=err_msg)
    fb_status: dict = {}
    reactivated = result.get("reactivated", False)
    result["data"] = _ensure_firebase_and_persist_uid(
        result.get("data"), one_time_plain if one_time else request.password, status_out=fb_status
    )
    created_user_row = _extract_created_user_row(result.get("data"))
    created_id = created_user_row.get("user_id") if created_user_row else None

    one_time_expires_at = None
    existing_account = False
    if one_time and not reactivated and created_id:
        if fb_status.get("firebase_created"):
            # The generated password is the one now in force in Firebase: flag the account so it must be changed.
            try:
                one_time_expires_at = password_policy.mark_password_change_required(str(created_id), one_time_plain)
            except Exception as exc:
                # The account would otherwise keep a mailed password with no forced change; do not send it.
                print(f"[users create] could not flag one-time password for {created_id}: {exc}")
                raise HTTPException(status_code=500, detail="User was created but the one-time password could not be recorded")
        else:
            # A Firebase account for this email already existed: its own password stays, nothing to flag or mail.
            existing_account = True
    
    # Audit log user creation / reactivation
    await log_audit_event(
        action="USER_REACTIVATED" if reactivated else "USER_CREATED",
        action_category="IAM",
        target_type="user",
        target_id=str(created_id) if created_id else None,
        target_name=created_user_row.get("name") if created_user_row else None,
        request=http_request,
        auth_ctx=auth_ctx,
        details={
            "email": created_user_row.get("email") if created_user_row else None,
            "position": created_user_row.get("position") if created_user_row else None,
            "reactivated": reactivated,
        },
    )

    if not reactivated:
        try:
            await _send_welcome_email(
                result.get("data"),
                one_time_plain if one_time_expires_at else (None if one_time else request.password),
                one_time_expires_at=one_time_expires_at,
                existing_account=existing_account,
            )
        except Exception as exc:
            print(f"[users create] Warning: Failed to send welcome email: {exc}")

        # Trigger Automated Notification Workflow Engine for USER_WELCOME
        try:
            if created_user_row and created_user_row.get("user_id"):
                from utils.notifications.workflow_engine import WorkflowEngine
                await WorkflowEngine.trigger_lifecycle(
                    trigger_lifecycle="USER_WELCOME",
                    user_id=created_user_row["user_id"],
                    payload={
                        "user_id": created_user_row["user_id"],
                        "name": created_user_row.get("name"),
                        "first_name": (created_user_row.get("name") or "").split()[0] if created_user_row.get("name") else "there",
                        "email": created_user_row.get("email"),
                        "company_id": created_user_row.get("company_id") or auth_ctx.company_id,
                        "position": created_user_row.get("position"),
                        "login_count": 0,
                    },
                    company_id=created_user_row.get("company_id") or auth_ctx.company_id,
                )
        except Exception as wf_exc:
            print(f"[users create] Warning: Failed to trigger USER_WELCOME workflow: {wf_exc}")
    return {
        "success": True,
        "data": {
            "user": result["data"],
            "reactivated": reactivated
        },
        "error": None
    }


@router.put("/{target_user_id}")
async def update_user_endpoint(
    target_user_id: str,
    request: UpdateUserRequest,
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    """Update user details."""
    updates = {k: v for k, v in request.dict().items() if v is not None}
    if "avatar_url" in updates:
        # Photos are uploaded through POST /{user_id}/avatar; arbitrary URLs are never stored.
        raise HTTPException(status_code=422, detail="Use the avatar upload endpoint to change your photo")
    if updates.get("phone"):
        from utils.db.users_db import normalize_phone
        updates["phone"] = normalize_phone(
            updates["phone"]
        )
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")
    result = await update_user(auth_ctx.user_id, target_user_id, updates)
    if result["error"]:
        err_msg = str(result["error"])
        if "already exists" in err_msg.lower():
            raise HTTPException(status_code=409, detail=err_msg)
        if "permission" in err_msg.lower():
            raise HTTPException(status_code=403, detail=err_msg)
        raise HTTPException(status_code=400, detail=err_msg)

    # Audit log user update
    await log_audit_event(
        action="USER_UPDATED",
        action_category="IAM",
        target_type="user",
        target_id=target_user_id,
        request=http_request,
        auth_ctx=auth_ctx,
        changes={"updated_fields": updates},
    )

    # /auth/me keeps a short in-process cache of the profile; drop it so the sidebar and
    # profile page see the new name/avatar on the next refresh.
    try:
        from routes.auth import invalidate_auth_me_l1_cache
        invalidate_auth_me_l1_cache(str(target_user_id))
    except Exception as cache_err:
        print(f"[update_user_endpoint] auth cache invalidation warning: {cache_err}")

    return {"user": result["data"], "message": "User updated successfully"}


def _own_profile_or_403(target_user_id: str, auth_ctx: RequestAuth) -> None:
    if str(auth_ctx.user_id) != str(target_user_id):
        raise HTTPException(status_code=403, detail="You can only change your own profile photo")


def _drop_auth_me_cache(user_id: str) -> None:
    try:
        from routes.auth import invalidate_auth_me_l1_cache
        invalidate_auth_me_l1_cache(str(user_id))
    except Exception as cache_err:
        print(f"[avatar] auth cache invalidation warning: {cache_err}")


def _read_avatar_url(user_id: str):
    # Client construction and the query are both blocking: call this via run_in_threadpool.
    row = get_service_supabase_client().table("users").select("avatar_url").eq("user_id", user_id).limit(1).execute()
    return (row.data or [{}])[0].get("avatar_url")


def _write_avatar_url(user_id: str, url) -> None:
    get_service_supabase_client().table("users").update({"avatar_url": url}).eq("user_id", user_id).execute()


@router.post("/{target_user_id}/avatar")
async def upload_user_avatar(
    target_user_id: str,
    file: UploadFile = File(...),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    """Upload (or replace) your own profile photo. JPEG/PNG/WebP, max 2 MB."""
    _own_profile_or_403(target_user_id, auth_ctx)
    data = await file.read(MAX_AVATAR_BYTES + 1)
    if len(data) > MAX_AVATAR_BYTES:
        raise HTTPException(status_code=413, detail="Image must be 2 MB or smaller")
    kind = sniff_image_type(data)
    if not kind:
        raise HTTPException(status_code=415, detail="Only JPG, PNG or WebP images are allowed")

    old_url = await run_in_threadpool(_read_avatar_url, target_user_id)

    url = await run_in_threadpool(upload_avatar, target_user_id, data, kind[0], kind[1])
    await run_in_threadpool(_write_avatar_url, target_user_id, url)
    await run_in_threadpool(delete_avatar_file, old_url)
    _drop_auth_me_cache(target_user_id)
    return {"avatar_url": url}


@router.delete("/{target_user_id}/avatar")
async def remove_user_avatar(
    target_user_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    """Remove your profile photo (the UI falls back to the default silhouette)."""
    _own_profile_or_403(target_user_id, auth_ctx)
    old_url = await run_in_threadpool(_read_avatar_url, target_user_id)
    await run_in_threadpool(_write_avatar_url, target_user_id, None)
    await run_in_threadpool(delete_avatar_file, old_url)
    _drop_auth_me_cache(target_user_id)
    return {"avatar_url": None}


@router.delete("/{target_user_id}")
async def delete_user_endpoint(
    target_user_id: str,
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    hard_delete: bool = Query(False)
):
    result = await delete_user(auth_ctx.user_id, target_user_id)
    if result["error"]:
        raise HTTPException(status_code=403, detail=result["error"])

    # Audit log user soft-deletion
    await log_audit_event(
        action="USER_SOFT_DELETED",
        action_category="IAM",
        target_type="user",
        target_id=target_user_id,
        request=http_request,
        auth_ctx=auth_ctx,
        changes={
            "is_active": {"old": True, "new": False},
            "employment_status": {"old": "ACTIVE", "new": "INACTIVE"},
        },
        details={"hard_delete_requested": hard_delete},
    )

    try:
        from utils.redis_client import invalidate_employees_bootstrap_cache, invalidate_user_caches
        effective_company = auth_ctx.company_id
        if effective_company:
            invalidate_employees_bootstrap_cache(effective_company)
        invalidate_user_caches(target_user_id)
    except Exception as cache_err:
        print(f"[delete_user_endpoint] Post-delete cache purge error: {cache_err}")

    return {"message": "User deleted successfully"}


@router.post("/{target_user_id}/roles")
async def assign_role(
    target_user_id: str,
    request: AssignRoleRequest,
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    result = await assign_user_role(auth_ctx.user_id, target_user_id, request.dict())
    if result["error"]:
        raise HTTPException(status_code=403, detail=result["error"])

    # Audit log role assignment
    await log_audit_event(
        action="ROLE_ASSIGNED",
        action_category="IAM",
        target_type="role_assignment",
        target_id=target_user_id,
        request=http_request,
        auth_ctx=auth_ctx,
        details=request.dict(),
    )

    return {"message": "Role assigned successfully", "assignment": result["data"]}


@router.get("/{target_user_id}/roles")
async def get_user_roles_endpoint(
    target_user_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    result = await get_user_roles(auth_ctx.user_id, target_user_id)
    if result["error"]:
        raise HTTPException(status_code=403, detail=result["error"])
    return {"roles": result["data"]}

@router.get("/by-email/{email}")
async def get_user_by_email_route(
    email: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    result = await get_user_by_email(auth_ctx.user_id, email, auth_ctx.claims)
    user_data = result.get("data")
    
    return {
        "success": True,
        "user": user_data,
        "error": None
    }


# @router.port("/bulk-create")
# async def bulk_create_users(
#     payload: dict,
#     auth: RequestAuth = Depends(get_request_auth_required)
# ):

@router.get("/by-phone/{phone}")
async def get_user_by_phone_route(
    phone: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    requesting_user_id = auth_ctx.user_id

    normalized_phone = normalize_phone(phone)

    result = await get_user_by_phone(
        requesting_user_id,
        normalized_phone,
        auth_ctx.claims
    )

    user_data = result.get("data")

    # --------------------------------------------------
    # Auto-link phone-auth Firebase UID to Lucid user
    # --------------------------------------------------
    try:

        if (
            user_data
            and auth_ctx.claims
            and auth_ctx.claims.get("uid")
        ):

            firebase_uid = str(
                auth_ctx.claims.get("uid")
            )

            user_id = str(
                user_data.get("user_id")
            )

            service_client = get_service_supabase_client()

            existing = (
                service_client
                .table("user_firebase_uids")
                .select("id")
                .eq("firebase_uid", firebase_uid)
                .limit(1)
                .execute()
            )

            existing_rows = (
                getattr(existing, "data", None)
                or []
            )

            if not existing_rows:

                service_client.table(
                    "user_firebase_uids"
                ).upsert({
                    "user_id": user_id,
                    "firebase_uid": firebase_uid,
                    "provider": "phone"
                }).execute()

                print(
                    f"[PHONE AUTH LINKED] "
                    f"user_id={user_id} "
                    f"firebase_uid={firebase_uid}"
                )

    except Exception as e:

        print(
            f"[PHONE AUTH LINK ERROR] {e}"
        )

    return {
        "success": True,
        "user": user_data,
        "error": None
    }


@router.post("/record-login")
async def record_user_login_route(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    user_id = auth_ctx.user_id
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
        
    result = await record_login_in_db(user_id)
    if result.get("error"):
        raise HTTPException(status_code=500, detail=result["error"])
        
    return {
        "success": True,
        "data": result["data"]
    }


@router.post("/{target_user_id}/resend-welcome-email", dependencies=[Depends(forbid_credentials_under_act_as)])  # issues credentials
async def resend_welcome_email_endpoint(
    target_user_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    """Resend welcome email to a user based on their company platform setting."""
    from utils.db.users_db import get_user_by_id
    user_res = await get_user_by_id(auth_ctx.user_id, target_user_id)
    user_data = user_res.get("data")
    if not user_data:
        raise HTTPException(status_code=404, detail="User not found")
    if password_policy.one_time_password_enabled():
        # New one-time password; the old one stops working. Only for an account that has not set its own password:
        # otherwise this would let an administrator reset a working user's password.
        if password_policy.password_change_state(str(target_user_id)) is None:
            raise HTTPException(
                status_code=409,
                detail="This user has already set their own password. They can use the password-reset flow instead.",
            )
        fb_rows = (
            get_service_supabase_client().table("users").select("firebase_uid")
            .eq("user_id", str(target_user_id)).limit(1).execute().data or []
        )
        firebase_uid = fb_rows[0].get("firebase_uid") if fb_rows else None
        if not firebase_uid:
            raise HTTPException(status_code=409, detail="This user has no sign-in account to issue a password for")
        try:
            plain, expires_at = await password_policy.issue_one_time_password_async(str(target_user_id), str(firebase_uid))
        except Exception as exc:
            print(f"[users resend] could not issue one-time password for {target_user_id}: {exc}")
            raise HTTPException(status_code=500, detail="Could not issue a new one-time password")
        await _send_welcome_email(user_data, plain, one_time_expires_at=expires_at)
        return {"success": True, "message": "A new one-time password was emailed"}
    await _send_welcome_email(user_data)
    return {"success": True, "message": "Welcome email sent successfully"}