from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from fastapi import APIRouter, Depends, Query

from services.voice.voice_reports_service import VoiceReportsService
from utils.auth import (
    RequestAuth,
    get_effective_company_id,
    get_request_auth_required,
    require_addon,
)
from utils.db.permissions import check_user_permission

_addon_dep = require_addon("voice_agent")

router = APIRouter(
    prefix="/api/voice/reports",
    tags=["Voice Agent Reports"],
)


async def _get_reports_auth_ctx(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    company_id: str = Depends(get_effective_company_id),
) -> Tuple[str, str, bool, bool]:
    """Resolve (company_id, user_id, is_admin_tier, is_super_admin) for Voice Agent Reports."""
    from utils.supabase_client import supabase_admin

    user_id = str(auth_ctx.user_id)
    is_dev = await check_user_permission(user_id, "developer")
    is_sa = is_dev or await check_user_permission(user_id, "super_admin")
    if not is_sa:
        await _addon_dep(company_id=company_id)

    is_admin_tier = is_sa
    if not is_admin_tier:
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
            if scope_type == "COMPANY" and scope_id == company_id and role_name in ("SUPER_ADMIN", "ADMIN", "MANAGER", "DEVELOPER", "CAMPAIGN"):
                is_admin_tier = True
                break

    return company_id, user_id, is_admin_tier, is_sa


@router.get("/summary")
async def get_voice_reports_summary(
    company_id: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    agent_id: Optional[str] = Query(default=None),
    direction: Optional[str] = Query(default=None),
    campaign_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    ctx: Tuple[str, str, bool, bool] = Depends(_get_reports_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_admin_tier, is_sa = ctx
    return await VoiceReportsService().get_summary(
        company_id=eff_company_id,
        user_id=user_id,
        is_admin_tier=is_admin_tier,
        is_super_admin=is_sa,
        filter_company_id=company_id,
        start_date=start_date,
        end_date=end_date,
        agent_id=agent_id,
        direction=direction,
        campaign_id=campaign_id,
        status=status,
    )


@router.get("/interactions")
async def list_voice_report_interactions(
    company_id: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    agent_id: Optional[str] = Query(default=None),
    direction: Optional[str] = Query(default=None),
    campaign_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: Tuple[str, str, bool, bool] = Depends(_get_reports_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_admin_tier, is_sa = ctx
    return await VoiceReportsService().list_interactions(
        company_id=eff_company_id,
        user_id=user_id,
        is_admin_tier=is_admin_tier,
        is_super_admin=is_sa,
        filter_company_id=company_id,
        start_date=start_date,
        end_date=end_date,
        agent_id=agent_id,
        direction=direction,
        campaign_id=campaign_id,
        status=status,
        search=search,
        sort_by=sort_by,
        sort_dir=sort_dir,
        page=page,
        page_size=page_size,
    )


@router.get("/interactions/{record_id:path}")
async def get_voice_report_interaction_detail(
    record_id: str,
    ctx: Tuple[str, str, bool, bool] = Depends(_get_reports_auth_ctx),
) -> Dict[str, Any]:
    eff_company_id, user_id, is_admin_tier, is_sa = ctx
    return await VoiceReportsService().get_interaction_detail(
        record_id=record_id,
        company_id=eff_company_id,
        user_id=user_id,
        is_admin_tier=is_admin_tier,
        is_super_admin=is_sa,
    )
