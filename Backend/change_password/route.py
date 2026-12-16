import asyncio
import os

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from utils.auth import RequestAuth, _ensure_firebase_admin_initialized, get_request_auth_jwt_required
from utils.auth_bridge import get_service_supabase_client
from utils.audit_logger import log_audit_event

router = APIRouter()


async def _verify_current_password_with_firebase(email: str, current_password: str, referer: str = None) -> bool:
    api_key = os.getenv("NEXT_PUBLIC_FIREBASE_API_KEY") or os.getenv("FIREBASE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing NEXT_PUBLIC_FIREBASE_API_KEY")

    endpoint = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={api_key}"
    payload = {
        "email": email,
        "password": current_password,
        "returnSecureToken": True,
    }

    headers = {}
    referer_val = referer or os.getenv("INTERNAL_API_BASE_URL")
    if referer_val:
        if not referer_val.endswith("/"):
            referer_val += "/"
        headers["Referer"] = referer_val

    async with httpx.AsyncClient(timeout=15.0) as client:
        response = await client.post(endpoint, json=payload, headers=headers)

    if response.status_code == 200:
        return True

    try:
        data = response.json()
        firebase_message = ((data.get("error") or {}).get("message") or "").upper()
    except Exception:
        firebase_message = ""

    if firebase_message in {"INVALID_LOGIN_CREDENTIALS", "INVALID_PASSWORD", "EMAIL_NOT_FOUND", "USER_DISABLED"}:
        return False

    print(f"[Firebase Auth Error] status={response.status_code}, message={firebase_message or 'UNKNOWN'}")
    raise RuntimeError(f"Firebase credential verification failed: status={response.status_code}")


@router.post("/change-password")
async def POST(
    req: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_jwt_required),
):
    try:
        body = await req.json()

        user_id = auth_ctx.user_id
        current_password = body.get("current_password")
        new_password = body.get("new_password")

        claims = auth_ctx.claims or {}
        firebase_claims = claims.get("firebase") if isinstance(claims, dict) else {}
        sign_in_provider = ""
        if isinstance(firebase_claims, dict):
            sign_in_provider = str(firebase_claims.get("sign_in_provider") or "").lower()
        is_password_provider = sign_in_provider in {"password", "email"}

        if is_password_provider and not current_password:
            return JSONResponse(
                {"error": "current_password is required"},
                status_code=400
            )

        # The verified ID token already carries the email and Firebase uid, so only fall back to
        # a Supabase lookup when either is missing (saves a DB round trip on the common path).
        email = (auth_ctx.email or claims.get("email") or "").strip().lower() if isinstance(claims, dict) else (auth_ctx.email or "").strip().lower()
        firebase_uid = (claims.get("uid") or claims.get("user_id") or claims.get("sub")) if (is_password_provider and isinstance(claims, dict)) else None
        db = None

        if not email or not firebase_uid:
            try:
                db = get_service_supabase_client()
                query = await asyncio.to_thread(
                    lambda: db.table("users")
                    .select("user_id,email,firebase_uid")
                    .eq("user_id", user_id)
                    .maybe_single()
                    .execute()
                )
                userData = query.data

                if not userData:
                    return JSONResponse(
                        {"error": "User not found"},
                        status_code=404
                    )
            except Exception as fetch_error:
                print(f"Error fetching user: {fetch_error}")
                return JSONResponse(
                    {"error": "User not found"},
                    status_code=404
                )

            email = email or (userData.get("email") or "").strip().lower()
            firebase_uid = firebase_uid or userData.get("firebase_uid")

        if not email:
            return JSONResponse(
                {"error": "User email not found"},
                status_code=400
            )

        # Validate current password only for password-based sign-ins.
        if is_password_provider:
            from utils import login_lockout
            try:
                login_lockout.enforce(email)
            except Exception as locked:
                return JSONResponse({"error": "Too many failed attempts. Please try again later."}, status_code=429,
                                    headers=getattr(locked, "headers", None) or {})
            try:
                req_referer = req.headers.get("referer") or req.headers.get("origin")
                is_valid = await _verify_current_password_with_firebase(email, current_password, referer=req_referer)
                if is_valid:
                    login_lockout.register_success(email)
                if not is_valid:
                    login_lockout.register_failure(email)
                    await log_audit_event(
                        action="USER_PASSWORD_CHANGE_FAILED",
                        action_category="SECURITY",
                        target_type="auth",
                        target_id=user_id,
                        target_name=email,
                        request=req,
                        auth_ctx=auth_ctx,
                        status="FAILED",
                        error_message="Current password is incorrect",
                        details={"email": email},
                    )
                    return JSONResponse(
                        {"error": "Current password is incorrect"},
                        status_code=401
                    )
            except RuntimeError as verify_error:
                print(f"Error verifying password with Firebase: {verify_error}")
                return JSONResponse(
                    {"error": "Error verifying current password"},
                    status_code=500
                )

        # If no new password provided, just return success after validating current password
        if not new_password or not new_password.strip():
            return JSONResponse({
                "message": "Current password validated successfully" if is_password_provider else "Federated sign-in detected; current password check skipped",
                "validated": True,
                "provider": sign_in_provider or "unknown"
            })

        from utils import password_policy
        weak = password_policy.is_weak_or_default(new_password, current_password if is_password_provider else None)
        if weak:
            return JSONResponse({"error": weak}, status_code=400)
        if password_policy.one_time_password_enabled():
            # While a one-time password is outstanding, "changing" it to itself must not lift the restriction, whichever
            # provider signed the user in (the current-password check above only exists for password sign-ins).
            try:
                same_as_issued = await asyncio.to_thread(
                    lambda: password_policy.password_change_state(str(user_id)) is not None
                    and password_policy.matches_stored_hash(str(user_id), new_password.strip())
                )
            except Exception as check_error:
                print(f"Could not compare against the issued password for {user_id}: {check_error}")
                same_as_issued = False
            if same_as_issued:
                return JSONResponse({"error": "Choose a password different from the one you were sent."}, status_code=400)

        # Update password in Firebase (source-of-truth).
        try:
            _ensure_firebase_admin_initialized()
            from firebase_admin import auth as firebase_auth

            if not firebase_uid:
                try:
                    firebase_uid = (await asyncio.to_thread(firebase_auth.get_user_by_email, email)).uid
                    # Backfill linkage opportunistically when missing.
                    backfill_db = db or get_service_supabase_client()
                    await asyncio.to_thread(
                        lambda: backfill_db.table("users").update({"firebase_uid": firebase_uid}).eq("user_id", user_id).execute()
                    )
                except firebase_auth.UserNotFoundError:
                    return JSONResponse(
                        {"error": "No Firebase account found for this user"},
                        status_code=404
                    )

            def _apply_password() -> None:
                firebase_auth.update_user(firebase_uid, password=new_password.strip())
                # Revoke refresh tokens so prior sessions must refresh/re-authenticate.
                firebase_auth.revoke_refresh_tokens(firebase_uid)

            await asyncio.to_thread(_apply_password)
        except Exception as update_error:
            print(f"Error updating Firebase password: {update_error}")
            return JSONResponse(
                {"error": "Failed to update password"},
                status_code=500
            )

        # The user now holds a password of their own: lift a one-time-password restriction and keep the stored hash in
        # step. Best effort: the Firebase password is already changed and is the credential that counts.
        try:
            if password_policy.one_time_password_enabled():
                await asyncio.to_thread(password_policy.clear_password_change_required, str(user_id), new_password.strip())
            else:
                await asyncio.to_thread(password_policy.store_password_hash, str(user_id), new_password.strip())
        except Exception as clear_error:
            print(f"Could not record the new password hash / clear must_change_password for {user_id}: {clear_error}")

        # Audit log successful password change
        await log_audit_event(
            action="USER_PASSWORD_CHANGED",
            action_category="SECURITY",
            target_type="auth",
            target_id=user_id,
            target_name=email,
            request=req,
            auth_ctx=auth_ctx,
            status="SUCCESS",
            details={"email": email},
        )

        return JSONResponse({
            "message": "Password changed successfully",
            "changed": True
        })

    except Exception as error:
        print(f"Change password unexpected error: {error}")
        import traceback
        traceback.print_exc()

        return JSONResponse(
            {"error": "Internal server error"},
            status_code=500
        )