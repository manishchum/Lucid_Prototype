from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Depends, Query

from services.voice.schemas import (
    AgentImportRequest,
    AgentImportResponse,
    AgentSyncResponse,
    OutboundAgentListResponse,
    OutboundAgentRecord,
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
    prefix="/api/voice/agents",
    tags=["Voice Agents"],
    dependencies=[Depends(_require_voice_agent_or_platform_admin)],
)


@router.get("", response_model=OutboundAgentListResponse)
async def list_outbound_agents(
    classification: Optional[str] = Query(
        None,
        description="Filter by classification: all, draft_testing, committed, deployed, campaign_associated",
    ),
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    company_id: str = Depends(get_effective_company_id),
) -> OutboundAgentListResponse:
    """List Lucid outbound agents for the active company from Supabase."""
    service = VoiceService()
    return service.list_agents(
        company_id,
        classification=classification,
        offset=offset,
        limit=limit,
    )


@router.post("/import", response_model=AgentImportResponse)
async def import_sarvam_agents(
    payload: AgentImportRequest,
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> AgentImportResponse:
    """Import authoritative Sarvam agent inventory (e.g., from Sarvam MCP) into Supabase."""
    service = VoiceService()
    return await service.import_agents(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        agents=payload.agents,
    )


@router.post("/sync", response_model=AgentSyncResponse)
async def sync_sarvam_agents(
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> AgentSyncResponse:
    """Sync Sarvam agents into Lucid's outbound_agents table."""
    service = VoiceService()
    return await service.sync_agents(company_id=company_id, user_id=str(auth_ctx.user_id))


@router.get("/{agent_id}", response_model=OutboundAgentRecord)
async def get_outbound_agent(
    agent_id: str,
    company_id: str = Depends(get_effective_company_id),
) -> OutboundAgentRecord:
    """Retrieve a single Lucid outbound agent by internal UUID."""
    service = VoiceService()
    return service.get_agent(company_id=company_id, agent_id=agent_id)
