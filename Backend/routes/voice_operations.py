from __future__ import annotations

from typing import Any, Dict, Optional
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

router = APIRouter(
    prefix="/api/voice/operations",
    tags=["Voice Operations (REST)"],
    dependencies=[Depends(require_addon("voice_agent"))],
)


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
    company_id: str = Depends(get_effective_company_id),
) -> Dict[str, Any]:
    service = VoiceOperationsService()
    return await service.list_agent_interactions(
        company_id=company_id,
        agent_id=agent_id,
        start_datetime=start_datetime,
        end_datetime=end_datetime,
        offset=offset,
        limit=limit,
    )


@router.get("/agents/{agent_id}/transcripts/{interaction_id:path}")
async def get_agent_transcript(
    agent_id: str,
    interaction_id: str,
    company_id: str = Depends(get_effective_company_id),
) -> Dict[str, Any]:
    service = VoiceOperationsService()
    return await service.get_agent_transcript(
        company_id=company_id,
        agent_id=agent_id,
        interaction_id=interaction_id,
    )


@router.get("/agents/{agent_id}/recordings/{interaction_id:path}")
async def get_agent_recording(
    agent_id: str,
    interaction_id: str,
    company_id: str = Depends(get_effective_company_id),
) -> Response:
    service = VoiceOperationsService()
    audio_bytes = await service.get_agent_recording(
        company_id=company_id,
        agent_id=agent_id,
        interaction_id=interaction_id,
    )
    return Response(content=audio_bytes, media_type="audio/wav")
