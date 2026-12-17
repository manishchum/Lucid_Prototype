from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from utils.supabase_client import supabase
from .sanitizer import mask_phone_number, sanitize_provider_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_service import VoiceService

logger = logging.getLogger(__name__)

_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")


class CreateOutboundCampaignRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=256)
    description: Optional[str] = Field(default=None, max_length=150)
    agent_version_id: Optional[str] = None
    app_version: int = Field(..., ge=1)
    start_timestamp: str = Field(..., min_length=1)
    end_timestamp: str = Field(..., min_length=1)
    allowed_schedule: Dict[str, Any]
    attempts_per_second: float = Field(default=0.5, ge=0.1, le=500.0)
    connection_configs: List[Dict[str, Any]] = Field(..., min_length=1)
    retry_config: Dict[str, Any] = Field(default_factory=lambda: {"max_retries": 0, "retry_interval_minutes": []})
    webhook_config: Optional[Dict[str, Any]] = None
    confirm_launch: bool = Field(
        ...,
        description="Explicit confirmation required before creating/launching a live campaign.",
    )


class StreamCohortRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=256)
    users: List[Dict[str, Any]] = Field(..., min_length=1, max_length=1000)

    @field_validator("users")
    @classmethod
    def _validate_users(cls, users: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cleaned: List[Dict[str, Any]] = []
        for idx, user in enumerate(users):
            if not isinstance(user, dict):
                raise ValueError(f"Cohort user at index {idx} must be an object")
            phone = str(user.get("user_phone_number") or user.get("phone_number") or "").strip()
            if not _E164_RE.match(phone):
                raise ValueError(
                    f"Cohort user {idx} has invalid user_phone_number '{mask_phone_number(phone)}' (E.164 required)"
                )
            entry = dict(user)
            entry.pop("phone_number", None)
            entry["user_phone_number"] = phone
            cleaned.append(entry)
        return cleaned


class VoiceOperationsService:
    """REST operations for Outbound Campaigns, Cohort Streaming, and Analytics."""

    def __init__(
        self,
        sarvam_service: Optional[SarvamService] = None,
        voice_service: Optional[VoiceService] = None,
    ) -> None:
        self.sarvam = sarvam_service or SarvamService()
        self.voice_service = voice_service or VoiceService(sarvam_service=self.sarvam)

    def _log_rest_op(
        self,
        *,
        company_id: str,
        user_id: str,
        operation: str,
        status: str,
        agent_id: Optional[str] = None,
        agent_version_id: Optional[str] = None,
        error_message: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        try:
            supabase.table("voice_agent_sync_logs").insert(
                {
                    "company_id": company_id,
                    "agent_id": agent_id,
                    "agent_version_id": agent_version_id,
                    "operation": operation,
                    "provider": "sarvam",
                    "transport": "rest",
                    "status": status,
                    "error_message": error_message,
                    "metadata": sanitize_provider_payload(metadata or {}),
                    "created_by": user_id,
                }
            ).execute()
        except Exception as exc:
            logger.warning("Failed to record voice_agent_sync_logs (%s): %s", operation, exc)

    def _require_external_agent_id(self, company_id: str, agent_id: str) -> str:
        agent = self.voice_service.get_agent(company_id, agent_id)
        if not agent.external_agent_id or agent.external_agent_id.startswith("lucid-draft-"):
            raise HTTPException(
                status_code=400,
                detail="Agent is a local draft without a linked external app_id.",
            )
        return agent.external_agent_id

    # ------------------------------------------------------------------
    # Outbound Campaigns & Cohort Streaming
    # ------------------------------------------------------------------
    async def create_outbound_campaign(
        self,
        *,
        company_id: str,
        user_id: str,
        agent_id: str,
        req: CreateOutboundCampaignRequest,
    ) -> Dict[str, Any]:
        if not req.confirm_launch:
            raise HTTPException(
                status_code=400,
                detail="Explicit confirmation (confirm_launch=true) is required to create an outbound campaign.",
            )

        ext_id = self._require_external_agent_id(company_id, agent_id)
        sarvam_payload: Dict[str, Any] = {
            "name": req.name,
            "start_timestamp": req.start_timestamp,
            "end_timestamp": req.end_timestamp,
            "allowed_schedule": req.allowed_schedule,
            "app_config": {
                "app_id": ext_id,
                "app_version": req.app_version,
                "attempts_per_second": req.attempts_per_second,
                "connection_configs": req.connection_configs,
            },
            "retry_config": req.retry_config,
        }
        if req.description:
            sarvam_payload["description"] = req.description
        if req.webhook_config:
            sarvam_payload["webhook_config"] = req.webhook_config

        try:
            detail = await self.sarvam.create_campaign(sarvam_payload)
        except SarvamAPIError as exc:
            self._log_rest_op(
                company_id=company_id,
                user_id=user_id,
                agent_id=agent_id,
                operation="create_outbound_campaign",
                status="failed",
                error_message=str(exc),
            )
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        now_iso = datetime.now(timezone.utc).isoformat()
        camp_row = {
            "company_id": company_id,
            "provider": "sarvam",
            "sarvam_campaign_id": detail.campaign_id,
            "campaign_name": detail.name,
            "description": detail.description,
            "campaign_status": detail.status,
            "sarvam_agent_id": ext_id,
            "sarvam_app_version": req.app_version,
            "outbound_agent_id": agent_id,
            "timezone": (detail.allowed_schedule.timezone if detail.allowed_schedule else None),
            "starts_at": detail.start_timestamp,
            "ends_at": detail.end_timestamp,
            "schedule_config": detail.allowed_schedule.model_dump() if detail.allowed_schedule else req.allowed_schedule,
            "campaign_metadata": sanitize_provider_payload(
                {
                    "attempts_per_second": detail.attempts_per_second,
                    "connection_configs": [c.model_dump() for c in detail.connection_configs],
                    "retry_config": detail.retry_config,
                }
            ),
            "raw_sarvam_response": sanitize_provider_payload(detail.raw_sarvam_response or {}),
            "is_active": True,
            "last_synced_at": now_iso,
            "created_by": user_id,
        }
        supabase.table("outbound_campaigns").upsert(
            camp_row, on_conflict="company_id,provider,sarvam_campaign_id"
        ).execute()

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            agent_id=agent_id,
            operation="create_outbound_campaign",
            status="success",
            metadata={"sarvam_campaign_id": detail.campaign_id},
        )
        return {"campaign": detail}

    async def stream_cohort_to_campaign(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        req: StreamCohortRequest,
    ) -> Dict[str, Any]:
        campaign = await self.voice_service.get_campaign(company_id=company_id, campaign_id=campaign_id)
        try:
            res = await self.sarvam.stream_cohort_users(
                campaign_id=campaign.campaign_id,
                name=req.name,
                users=req.users,
            )
        except SarvamAPIError as exc:
            self._log_rest_op(
                company_id=company_id,
                user_id=user_id,
                operation="stream_cohort_users",
                status="failed",
                error_message=str(exc),
                metadata={"campaign_id": campaign.campaign_id, "user_count": len(req.users)},
            )
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            operation="stream_cohort_users",
            status="success",
            metadata={"campaign_id": campaign.campaign_id, "user_count": len(req.users)},
        )
        return res

    # ------------------------------------------------------------------
    # Analytics, Transcripts & Recordings (Tenant-Scoped)
    # ------------------------------------------------------------------
    async def list_agent_interactions(
        self,
        *,
        company_id: str,
        agent_id: str,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> Dict[str, Any]:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        try:
            return await self.sarvam.list_interactions(
                app_id=ext_id,
                start_datetime=start_datetime,
                end_datetime=end_datetime,
                offset=offset,
                limit=limit,
            )
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    async def get_agent_transcript(
        self,
        *,
        company_id: str,
        agent_id: str,
        interaction_id: str,
    ) -> Dict[str, Any]:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        try:
            return await self.sarvam.get_interaction_transcript(app_id=ext_id, interaction_id=interaction_id)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    async def get_agent_recording(
        self,
        *,
        company_id: str,
        agent_id: str,
        interaction_id: str,
    ) -> bytes:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        try:
            audio = await self.sarvam.get_interaction_recording(app_id=ext_id, interaction_id=interaction_id)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        if audio is None:
            raise HTTPException(status_code=404, detail="Recording not found for this interaction")
        return audio
