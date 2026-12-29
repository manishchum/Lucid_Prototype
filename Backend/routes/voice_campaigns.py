from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, Query

from services.voice.schemas import (
    CampaignLinkedAgentResponse,
    OutboundCampaignDetail,
    OutboundCampaignListResponse,
    VoiceSyncResponse,
)
from services.voice.voice_service import VoiceService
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
    prefix="/api/voice/campaigns",
    tags=["Voice Campaigns"],
    dependencies=[Depends(_require_voice_agent_or_platform_admin)],
)


@router.get("", response_model=OutboundCampaignListResponse)
async def list_outbound_campaigns(
    status: Optional[str] = Query(None, description="Filter by campaign status"),
    search: Optional[str] = Query(None, description="Search by campaign name or ID"),
    agent_id: Optional[str] = Query(None, description="Filter by linked Lucid or Sarvam agent ID"),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
    company_id: str = Depends(get_effective_company_id),
) -> OutboundCampaignListResponse:
    """Fetch live outbound campaigns from Sarvam enriched with Lucid agent links."""
    service = VoiceService()
    return await service.list_campaigns(
        company_id=company_id,
        status=status,
        search=search,
        agent_id=agent_id,
        offset=offset,
        limit=limit,
    )


@router.get("/{campaign_id}", response_model=OutboundCampaignDetail)
async def get_outbound_campaign(
    campaign_id: str,
    company_id: str = Depends(get_effective_company_id),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> OutboundCampaignDetail:
    """Retrieve full details for a single Sarvam outbound campaign."""
    uid = str(auth_ctx.user_id or "")
    is_dev_or_sa = bool(
        uid and (await check_user_permission(uid, "developer") or await check_user_permission(uid, "super_admin"))
    )
    service = VoiceService()
    return await service.get_campaign(
        company_id=company_id,
        campaign_id=campaign_id,
        allow_any_company=is_dev_or_sa,
    )


@router.get("/{campaign_id}/agent", response_model=CampaignLinkedAgentResponse)
async def get_outbound_campaign_agent(
    campaign_id: str,
    company_id: str = Depends(get_effective_company_id),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> CampaignLinkedAgentResponse:
    """Retrieve the linked Lucid/Sarvam agent for an outbound campaign from Supabase."""
    uid = str(auth_ctx.user_id or "")
    is_dev_or_sa = bool(
        uid and (await check_user_permission(uid, "developer") or await check_user_permission(uid, "super_admin"))
    )
    service = VoiceService()
    return await service.get_campaign_agent(
        company_id=company_id,
        campaign_id=campaign_id,
        allow_any_company=is_dev_or_sa,
    )


sync_router = APIRouter(
    prefix="/api/voice",
    tags=["Voice Sync"],
    dependencies=[Depends(_require_voice_agent_or_platform_admin)],
)


@sync_router.post("/sync", response_model=VoiceSyncResponse)
async def sync_voice_campaigns_and_agents(
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> VoiceSyncResponse:
    """Synchronize outbound campaigns and agents from Sarvam into Supabase."""
    service = VoiceService()
    return await service.sync_all(company_id=company_id, user_id=str(auth_ctx.user_id))
