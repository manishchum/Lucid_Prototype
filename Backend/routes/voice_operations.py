from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from services.voice.voice_operations_service import (
    CreateDeploymentRequest,
    CreateOutboundCampaignRequest,
    DeploymentRecord,
    PhoneTestCallRequest,
    SimulatedTestRequest,
    StreamCohortRequest,
    TestCallRecord,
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


@router.get("/agents/{agent_id}/test-suites")
async def list_agent_test_suites(
    agent_id: str,
    company_id: str = Depends(get_effective_company_id),
) -> List[Dict[str, Any]]:
    service = VoiceOperationsService()
    return await service.list_test_suites(company_id=company_id, agent_id=agent_id)


@router.post("/agents/{agent_id}/tests/simulated", response_model=TestCallRecord)
async def run_simulated_test(
    agent_id: str,
    payload: SimulatedTestRequest,
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> TestCallRecord:
    service = VoiceOperationsService()
    return await service.run_simulated_test(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        agent_id=agent_id,
        req=payload,
    )


@router.post("/agents/{agent_id}/tests/phone", response_model=TestCallRecord)
async def place_phone_test_call(
    agent_id: str,
    payload: PhoneTestCallRequest,
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> TestCallRecord:
    service = VoiceOperationsService()
    return await service.place_phone_test_call(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        agent_id=agent_id,
        req=payload,
    )


@router.get("/agents/{agent_id}/tests", response_model=List[TestCallRecord])
async def list_agent_test_calls(
    agent_id: str,
    company_id: str = Depends(get_effective_company_id),
) -> List[TestCallRecord]:
    service = VoiceOperationsService()
    return service.list_test_calls(company_id=company_id, agent_id=agent_id)


@router.post("/agents/{agent_id}/deployments", response_model=DeploymentRecord)
async def create_inbound_deployment(
    agent_id: str,
    payload: CreateDeploymentRequest,
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> DeploymentRecord:
    service = VoiceOperationsService()
    return await service.create_deployment(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        agent_id=agent_id,
        req=payload,
    )


@router.get("/deployments", response_model=List[DeploymentRecord])
async def list_deployments(
    agent_id: Optional[str] = Query(None),
    company_id: str = Depends(get_effective_company_id),
) -> List[DeploymentRecord]:
    service = VoiceOperationsService()
    return service.list_deployments(company_id=company_id, agent_id=agent_id)


@router.put("/deployments/{deployment_id}/status", response_model=DeploymentRecord)
async def update_deployment_status(
    deployment_id: str,
    status: Literal["active", "paused"] = Query(...),
    company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> DeploymentRecord:
    service = VoiceOperationsService()
    return await service.update_deployment_status(
        company_id=company_id,
        user_id=str(auth_ctx.user_id),
        deployment_id=deployment_id,
        action=status,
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
