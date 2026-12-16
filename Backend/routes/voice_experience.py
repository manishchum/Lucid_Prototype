from __future__ import annotations

import os
from typing import Any, Dict, Optional, Tuple
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request

from services.voice.voice_experience_service import (
    CallLogListResponse,
    CampaignExecutionAnalyticsResponse,
    OutboundCampaignExecuteRequest,
    OutboundCampaignExecuteResponse,
    PracticeCallStartRequest,
    PracticeCallStartResponse,
    PracticeCallStatusResponse,
    VoiceExperienceCampaignDetail,
    VoiceExperienceListResponse,
    VoiceExperienceService,
    VoiceScenarioRecord,
    VoiceScenarioUpsertRequest,
)
from utils.auth import (
    RequestAuth,
    get_effective_company_id,
    get_request_auth_required,
    require_addon,
)
from utils.db.permissions import check_user_permission

_addon_dep = require_addon("voice_agent")


async def require_voice_agent_or_developer(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    company_id: str = Depends(get_effective_company_id),
) -> Tuple[str, str, bool]:
    """Allow developers regardless of company addon; enforce 'voice_agent' addon for normal users."""
    user_id = str(auth_ctx.user_id)
    is_dev = await check_user_permission(user_id, "developer")
    if is_dev:
        return company_id, user_id, True
    await _addon_dep(company_id=company_id)
    return company_id, user_id, False


router = APIRouter(
    prefix="/api/voice/experience",
    tags=["Voice Agents Outbound Execution"],
)


@router.get("/campaigns", response_model=VoiceExperienceListResponse)
async def list_authorized_campaigns(
    company_id: Optional[str] = Query(default=None, description="Developer-only company filter ('all' or company UUID)"),
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> VoiceExperienceListResponse:
    """List outbound campaigns authorized for the user (or all/filtered companies for developers)."""
    eff_company_id, user_id, is_dev = ctx
    service = VoiceExperienceService()
    return await service.list_campaigns(
        company_id=eff_company_id,
        user_id=user_id,
        is_developer=is_dev,
        filter_company_id=company_id,
    )


@router.get("/campaigns/{campaign_id}", response_model=VoiceExperienceCampaignDetail)
async def get_authorized_campaign_detail(
    campaign_id: str,
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> VoiceExperienceCampaignDetail:
    """Get sanitized outbound campaign details after verifying access."""
    eff_company_id, user_id, is_dev = ctx
    service = VoiceExperienceService()
    return await service.get_campaign_detail(
        company_id=eff_company_id,
        user_id=user_id,
        campaign_id=campaign_id,
        is_developer=is_dev,
    )


@router.post("/campaigns/{campaign_id}/execute", response_model=OutboundCampaignExecuteResponse)
async def execute_outbound_campaign(
    campaign_id: str,
    payload: OutboundCampaignExecuteRequest,
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> OutboundCampaignExecuteResponse:
    """Stream an authorized calling cohort into the existing Sarvam outbound campaign."""
    eff_company_id, user_id, _is_dev = ctx
    service = VoiceExperienceService()
    return await service.execute_campaign(
        company_id=eff_company_id,
        user_id=user_id,
        campaign_id=campaign_id,
        req=payload,
    )


@router.get("/campaigns/{campaign_id}/executions", response_model=CampaignExecutionAnalyticsResponse)
async def get_campaign_execution_analytics(
    campaign_id: str,
    company_id: Optional[str] = Query(default=None),
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> CampaignExecutionAnalyticsResponse:
    """Fetch company-segregated execution status and interaction analytics."""
    eff_company_id, user_id, is_dev = ctx
    service = VoiceExperienceService()
    return await service.get_campaign_executions(
        company_id=eff_company_id,
        user_id=user_id,
        campaign_id=campaign_id,
        is_developer=is_dev,
        filter_company_id=company_id,
    )


@router.get("/call-logs", response_model=CallLogListResponse)
async def list_company_segregated_call_logs(
    company_id: Optional[str] = Query(default=None, description="Developer-only company filter ('all' or company UUID)"),
    campaign_id: Optional[str] = Query(default=None),
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> CallLogListResponse:
    """List company-segregated call logs & execution records."""
    eff_company_id, user_id, is_dev = ctx
    service = VoiceExperienceService()
    return await service.list_call_logs(
        company_id=eff_company_id,
        user_id=user_id,
        is_developer=is_dev,
        filter_company_id=company_id,
        campaign_id=campaign_id,
    )


@router.get("/campaigns/{campaign_id}/scenario", response_model=VoiceScenarioRecord)
async def get_voice_agent_scenario(
    campaign_id: str,
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> VoiceScenarioRecord:
    """Get the stored scenario, simulation rules, and evaluation criteria for a campaign."""
    eff_company_id, user_id, is_dev = ctx
    return VoiceExperienceService().get_campaign_scenario(
        company_id=eff_company_id,
        user_id=user_id,
        campaign_id=campaign_id,
        is_developer=is_dev,
    )


@router.put("/campaigns/{campaign_id}/scenario", response_model=VoiceScenarioRecord)
async def upsert_voice_agent_scenario(
    campaign_id: str,
    payload: VoiceScenarioUpsertRequest,
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> VoiceScenarioRecord:
    """Create or update the scenario, rules, and criteria for a campaign (developer only)."""
    _eff_company_id, user_id, is_dev = ctx
    if not is_dev:
        raise HTTPException(status_code=403, detail="Developer privileges required to edit scenarios.")
    return VoiceExperienceService().upsert_campaign_scenario(
        campaign_id=campaign_id,
        user_id=user_id,
        req=payload,
    )


@router.post("/campaigns/{campaign_id}/call", response_model=PracticeCallStartResponse)
async def start_voice_agent_practice_call(
    campaign_id: str,
    payload: PracticeCallStartRequest,
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> PracticeCallStartResponse:
    """Add one or more recipients to the campaign's Sarvam cohort for scheduled outbound calling."""
    eff_company_id, user_id, is_dev = ctx
    return await VoiceExperienceService().start_practice_call(
        company_id=eff_company_id,
        user_id=user_id,
        campaign_id=campaign_id,
        is_developer=is_dev,
        req=payload,
    )


@router.get("/campaigns/{campaign_id}/calls/{attempt_id}", response_model=PracticeCallStatusResponse)
async def get_voice_agent_practice_call_status(
    campaign_id: str,
    attempt_id: str,
    ctx: Tuple[str, str, bool] = Depends(require_voice_agent_or_developer),
) -> PracticeCallStatusResponse:
    """Poll live call status and post-call summary/transcript for a 1-to-1 session."""
    eff_company_id, user_id, is_dev = ctx
    return await VoiceExperienceService().get_practice_call_status(
        company_id=eff_company_id,
        user_id=user_id,
        campaign_id=campaign_id,
        attempt_id=attempt_id,
        is_developer=is_dev,
    )


webhook_router = APIRouter(
    prefix="/api/voice/webhooks",
    tags=["Voice Webhooks"],
)


@webhook_router.post("/sarvam")
async def receive_sarvam_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
) -> Dict[str, Any]:
    """Verify Sarvam-Signature, persist idempotently, enqueue ARQ processing, and return 200 OK."""
    from services.voice.voice_webhook_service import VoiceWebhookService
    from utils.arq_client import enqueue_job

    raw_body = await request.body()
    svc = VoiceWebhookService()
    response_body, event_id = svc.ingest_sarvam_webhook(
        raw_body=raw_body,
        headers=dict(request.headers),
    )

    if event_id:
        job = await enqueue_job(
            "process_voiceagent_webhook_event",
            event_id,
            _job_id=f"voice-webhook:{event_id}",
        )
        if job is None:
            background_tasks.add_task(svc.process_webhook_event, event_id)

    return response_body
