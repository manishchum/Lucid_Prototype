from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional, Tuple
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from services.voice.voice_operations_service import (
    CreateOutboundCampaignRequest,
    StreamCohortRequest,
    VoiceOperationsService,
)
from utils.auth import (
    RequestAuth,
    get_effective_company_id,
    get_request_auth_required,
    require_addon,
    require_company_admin,
)
from utils.db.permissions import check_user_permission

_addon_dep = require_addon("voice_agent")


async def _require_voice_agent_or_platform_admin(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    company_id: str = Depends(get_effective_company_id),
) -> None:
    uid = str(auth_ctx.user_id or "")
    if uid and (await check_user_permission(uid, "developer") or await check_user_permission(uid, "super_admin")):
        return
    await _addon_dep(company_id=company_id)


router = APIRouter(
    prefix="/api/voice/operations",
    tags=["Voice Operations (REST)"],
    dependencies=[Depends(_require_voice_agent_or_platform_admin)],
)


async def _get_ops_scope_ctx(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    company_id: str = Depends(get_effective_company_id),
) -> Tuple[str, str, bool, bool]:
    """Resolve (company_id, user_id, is_super_admin, is_company_admin) for scoped read operations."""
    from utils.supabase_client import supabase_admin

    user_id = str(auth_ctx.user_id)
    is_dev = await check_user_permission(user_id, "developer")
    is_sa = is_dev or await check_user_permission(user_id, "super_admin")
    is_ca = is_sa
    if not is_ca:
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
            if scope_type == "COMPANY" and scope_id == company_id and role_name in ("SUPER_ADMIN", "ADMIN", "CEO", "DEVELOPER"):
                is_ca = True
                break
    return company_id, user_id, is_sa, is_ca


@router.post("/agents/{agent_id}/campaigns")
async def create_outbound_campaign(
    agent_id: str,
    payload: CreateOutboundCampaignRequest,
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> Dict[str, Any]:
    service = VoiceOperationsService()
    return await service.create_outbound_campaign(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        agent_id=agent_id,
        req=payload,
    )


@router.post("/campaigns/{campaign_id}/cohorts/stream")
async def stream_campaign_cohort(
    campaign_id: str,
    payload: StreamCohortRequest,
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> Dict[str, Any]:
    service = VoiceOperationsService()
    return await service.stream_cohort_to_campaign(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        campaign_id=campaign_id,
        req=payload,
    )


@router.get("/agents/{agent_id}/interactions")
async def list_agent_interactions(
    agent_id: str,
    start_datetime: Optional[str] = Query(None),
    end_datetime: Optional[str] = Query(None),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    ctx: Tuple[str, str, bool, bool] = Depends(_get_ops_scope_ctx),
) -> Dict[str, Any]:
    company_id, user_id, is_sa, is_ca = ctx
    service = VoiceOperationsService()
    return await service.list_agent_interactions(
        company_id=company_id,
        agent_id=agent_id,
        start_datetime=start_datetime,
        end_datetime=end_datetime,
        offset=offset,
        limit=limit,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
    )


@router.get("/agents/{agent_id}/transcripts/{interaction_id:path}")
async def get_agent_transcript(
    agent_id: str,
    interaction_id: str,
    ctx: Tuple[str, str, bool, bool] = Depends(_get_ops_scope_ctx),
) -> Dict[str, Any]:
    company_id, user_id, is_sa, is_ca = ctx
    service = VoiceOperationsService()
    return await service.get_agent_transcript(
        company_id=company_id,
        agent_id=agent_id,
        interaction_id=interaction_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
    )


@router.get("/agents/{agent_id}/recordings/{interaction_id:path}")
async def get_agent_recording(
    agent_id: str,
    interaction_id: str,
    ctx: Tuple[str, str, bool, bool] = Depends(_get_ops_scope_ctx),
) -> Response:
    company_id, user_id, is_sa, is_ca = ctx
    service = VoiceOperationsService()
    audio_bytes = await service.get_agent_recording(
        company_id=company_id,
        agent_id=agent_id,
        interaction_id=interaction_id,
        user_id=user_id,
        is_super_admin=is_sa,
        is_company_admin=is_ca,
    )
    return Response(content=audio_bytes, media_type="audio/wav")
