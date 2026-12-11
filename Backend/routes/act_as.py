"""Developer act-as sessions (see utils/act_as.py). Start, inspect and end an audited, one-hour session in a
customer company. Replaces the X-Company-ID header override."""
import logging
import os
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from utils import act_as
from utils.audit_logger import log_audit_event
from utils.auth import RequestAuth, get_request_auth_required

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth/act-as", tags=["Act-as"])


class StartActAsRequest(BaseModel):
    company_id: str
    role: str = Field("admin", description="effective role: user | manager | admin | super_admin")
    reason: Optional[str] = Field(None, max_length=200)


def _public(session: dict) -> dict:
    return {
        "session_id": session["session_id"],
        "company_id": session["company_id"],
        "role": session["role"],
        "started_at": session["started_at"],
        "expires_at": session["expires_at"],
    }


def _mfa_required() -> bool:
    return os.getenv("AUTH_REQUIRE_MFA_FOR_ACT_AS", "false").strip().lower() in ("1", "true", "yes")


def _signed_in_with_second_factor(claims) -> bool:
    """Firebase marks tokens issued after a second factor with firebase.sign_in_second_factor."""
    firebase = (claims or {}).get("firebase") or {}
    return bool(firebase.get("sign_in_second_factor"))


async def _require_platform_user(auth_ctx: RequestAuth) -> None:
    # A real, verified person: never a worker credential, never a legacy header identity.
    if auth_ctx.source != "firebase" or not auth_ctx.user_id:
        raise HTTPException(status_code=403, detail="Act-as requires a signed-in developer")
    if not await act_as.is_platform_user(auth_ctx.user_id):
        raise HTTPException(status_code=403, detail="Only developers can start an act-as session")


@router.post("")
async def start_act_as(
    payload: StartActAsRequest,
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    await _require_platform_user(auth_ctx)

    role = act_as._norm_role(payload.role)
    if role not in act_as.ALLOWED_ROLES:
        raise HTTPException(status_code=400, detail=f"role must be one of {', '.join(act_as.ALLOWED_ROLES)}")

    if act_as.get_active_session(auth_ctx.user_id):
        # No chaining, and no silent replacement: end the current session first.
        raise HTTPException(status_code=409, detail="An act-as session is already active; end it first")

    if _mfa_required() and not _signed_in_with_second_factor(auth_ctx.claims):
        raise HTTPException(status_code=403, detail="Multi-factor authentication is required to act as a company")

    from utils.auth_bridge import get_service_supabase_client

    try:
        rows = (
            get_service_supabase_client()
            .table("companies")
            .select("company_id, name")
            .eq("company_id", payload.company_id)
            .limit(1)
            .execute()
            .data
            or []
        )
    except Exception:
        raise HTTPException(status_code=503, detail="Could not verify the company")
    if not rows:
        raise HTTPException(status_code=404, detail="Company not found")

    session = act_as.start_session(auth_ctx.user_id, payload.company_id, role, payload.reason)

    # Audit trail (durable, awaited) plus an alert line. The alert channel is wired later (observability);
    # the structured log line below is what an alert rule will match on.
    logger.warning(
        "[ACT-AS][ALERT] developer=%s company=%s role=%s session=%s reason=%s",
        auth_ctx.user_id, payload.company_id, role, session["session_id"], session.get("reason"),
    )
    await log_audit_event(
        action="ACT_AS_STARTED",
        action_category="IAM",
        target_type="company",
        target_id=payload.company_id,
        target_name=rows[0].get("name"),
        company_id=payload.company_id,
        request=http_request,
        auth_ctx=auth_ctx,
        details={"effective_role": role, "reason": session.get("reason"), "session_id": session["session_id"],
                 "expires_at": session["expires_at"]},
    )
    return {"success": True, "data": _public(session)}


@router.get("")
async def current_act_as(auth_ctx: RequestAuth = Depends(get_request_auth_required)):
    session = act_as.get_active_session(auth_ctx.user_id)
    return {"success": True, "data": _public(session) if session else None}


@router.delete("")
async def end_act_as(
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    session = act_as.end_session(auth_ctx.user_id)
    if session:
        await log_audit_event(
            action="ACT_AS_ENDED",
            action_category="IAM",
            target_type="company",
            target_id=session["company_id"],
            company_id=session["company_id"],
            request=http_request,
            auth_ctx=auth_ctx,
            details={"session_id": session["session_id"], "effective_role": session["role"]},
        )
    return {"success": True, "data": None}
