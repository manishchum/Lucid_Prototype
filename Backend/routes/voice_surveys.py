from __future__ import annotations

from typing import Any, Dict, Optional, Tuple
from fastapi import APIRouter, Depends, HTTPException, Query

from services.voice.voice_survey_service import SurveyExecuteRequest, VoiceSurveyService
from utils.auth import (
    RequestAuth,
    get_effective_company_id,
    get_request_auth_required,
    require_addon,
)
from utils.db.permissions import check_user_permission

_addon_dep = require_addon("voice_agent")

router = APIRouter(
    prefix="/api/voice-surveys",
    tags=["Voice Surveys"],
)


async def _get_survey_auth_ctx(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    company_id: str = Depends(get_effective_company_id),
) -> Tuple[str, str, bool, bool]:
    """Resolve (company_id, user_id, is_super_admin, is_company_admin) with scoped role check."""
    from datetime import datetime, timezone
    from utils.supabase_client import supabase_admin

    user_id = str(auth_ctx.user_id)
    is_dev = await check_user_permission(user_id, "developer")
    is_sa = is_dev or await check_user_permission(user_id, "super_admin")
    if not is_sa:
        await _addon_dep(company_id=company_id)

    is_ca = False
    if is_sa:
        is_ca = True
    else:
        now_iso = datetime.now(timezone.utc).isoformat()
        resp = (
            supabase_admin.table("user_role_assignments")
            .select("scope_type, scope_id, is_active, expires_at, role:roles(name)")
            .eq("user_id", user_id)
            .execute()
        )
        for row in resp.data or []:
            if row.get("is_active") is False:
                continue
            exp = row.get("expires_at")
            if exp and str(exp) <= now_iso:
                continue
            role_node = row.get("role") or {}
            if isinstance(role_node, list) and role_node:
                role_node = role_node[0]
            role_name = str((role_node or {}).get("name") or "").strip().upper()
            scope_type = str(row.get("scope_type") or "").strip().upper()
            scope_id = str(row.get("scope_id") or "").strip()
            if scope_type == "COMPANY" and scope_id == company_id and role_name in ("SUPER_ADMIN", "ADMIN", "DEVELOPER", "CAMPAIGN"):
                is_ca = True
                break

    return company_id, user_id, is_sa, is_ca


@router.get("/companies/{company_id}/employees")
async def list_survey_company_employees(
    company_id: str,
    department_id: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    ctx: Tuple[str, str, bool, bool] = Depends(_get_survey_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_sa, is_ca = ctx
    if not is_sa and company_id != eff_company_id:
        raise HTTPException(status_code=403, detail="Forbidden: cross-company employee access denied.")
    return VoiceSurveyService().list_company_employees(
        company_id=company_id if is_sa else eff_company_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
        department_id=department_id,
        search=search,
    )


@router.get("/campaigns")
async def list_survey_campaigns(
    company_id: Optional[str] = Query(default=None),
    ctx: Tuple[str, str, bool, bool] = Depends(_get_survey_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_sa, _is_ca = ctx
    target_company = company_id if (is_sa and company_id) else eff_company_id
    return VoiceSurveyService().list_company_campaigns(
        company_id=target_company,
        user_id=user_id,
        is_super_admin=is_sa,
    )


@router.post("/execute")
async def execute_voice_survey(
    payload: SurveyExecuteRequest,
    ctx: Tuple[str, str, bool, bool] = Depends(_get_survey_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_sa, is_ca = ctx
    return await VoiceSurveyService().execute_survey(
        company_id=eff_company_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
        req=payload,
    )


@router.get("/batches/{batch_id}")
async def get_voice_survey_batch(
    batch_id: str,
    ctx: Tuple[str, str, bool, bool] = Depends(_get_survey_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_sa, is_ca = ctx
    return VoiceSurveyService().get_batch_detail(
        company_id=eff_company_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
        batch_id=batch_id,
    )


@router.get("/executions")
async def list_voice_survey_executions(
    company_id: Optional[str] = Query(default=None),
    department_id: Optional[str] = Query(default=None),
    campaign_id: Optional[str] = Query(default=None),
    batch_id: Optional[str] = Query(default=None),
    employee_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    ctx: Tuple[str, str, bool, bool] = Depends(_get_survey_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_sa, is_ca = ctx
    return VoiceSurveyService().list_executions(
        company_id=eff_company_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
        filter_company_id=company_id,
        department_id=department_id,
        campaign_id=campaign_id,
        batch_id=batch_id,
        employee_id=employee_id,
        status=status,
        start_date=start_date,
        end_date=end_date,
        limit=limit,
    )


@router.get("/executions/{execution_id}")
async def get_voice_survey_execution_detail(
    execution_id: str,
    ctx: Tuple[str, str, bool, bool] = Depends(_get_survey_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_sa, is_ca = ctx
    return VoiceSurveyService().get_execution_detail(
        company_id=eff_company_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
        execution_id=execution_id,
    )
