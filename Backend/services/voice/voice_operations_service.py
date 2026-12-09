from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Literal, Optional
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from utils.supabase_client import supabase
from .sanitizer import mask_phone_number, sanitize_provider_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_service import VoiceService

logger = logging.getLogger(__name__)


def _raise_builder_db_error(exc: Exception, operation: str, company_id: str) -> None:
    """Translate Supabase/PostgREST errors into safe HTTPExceptions."""
    msg = str(exc)
    if "PGRST205" in msg or "42P01" in msg or "does not exist" in msg:
        raise HTTPException(
            status_code=503,
            detail="Voice operations database tables are not yet initialized.",
        ) from exc
    logger.exception("Voice operations DB error during %s (company=%s)", operation, company_id)
    raise HTTPException(status_code=500, detail=f"Database error during {operation}.") from exc

_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")


class SimulatedTestRequest(BaseModel):
    test_suite_id: str = Field(..., min_length=1, max_length=128)
    agent_version_id: Optional[str] = None
    app_version: Optional[int] = Field(default=None, ge=1)


class PhoneTestCallRequest(BaseModel):
    phone_numbers: List[str] = Field(..., min_length=1, max_length=10)
    agent_version_id: Optional[str] = None
    app_version: Optional[int] = Field(default=None, ge=1)
    app_variables: Dict[str, str] = Field(default_factory=dict)
    confirm_call: bool = Field(
        ...,
        description="Explicit confirmation required before placing real phone calls.",
    )

    @field_validator("phone_numbers")
    @classmethod
    def _validate_e164(cls, numbers: List[str]) -> List[str]:
        cleaned: List[str] = []
        for num in numbers:
            val = str(num or "").strip()
            if not _E164_RE.match(val):
                raise ValueError(f"Phone number '{mask_phone_number(val)}' must be in E.164 format (e.g. +919876543210)")
            cleaned.append(val)
        return cleaned


class CreateDeploymentRequest(BaseModel):
    deployment_name: str = Field(..., min_length=1, max_length=256)
    agent_version_id: Optional[str] = None
    app_version: int = Field(..., ge=1)
    connection_configs: List[Dict[str, Any]] = Field(..., min_length=1)
    inbound_config: Optional[Dict[str, Any]] = None
    webhook_config: Optional[Dict[str, Any]] = None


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


class TestCallRecord(BaseModel):
    id: str
    company_id: str
    agent_id: str
    agent_version_id: Optional[str] = None
    test_type: str
    sarvam_attempt_id: Optional[str] = None
    sarvam_run_id: Optional[str] = None
    test_phone_reference: Optional[str] = None
    status: str
    result: Dict[str, Any] = Field(default_factory=dict)
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None


class DeploymentRecord(BaseModel):
    id: str
    company_id: str
    agent_id: str
    agent_version_id: Optional[str] = None
    campaign_id: Optional[str] = None
    sarvam_deployment_id: Optional[str] = None
    sarvam_agent_id: Optional[str] = None
    sarvam_version_id: Optional[int] = None
    deployment_type: str
    deployment_name: str
    status: str
    sync_status: str
    channel_config: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


def _row_to_test_call(row: Dict[str, Any]) -> TestCallRecord:
    return TestCallRecord(
        id=str(row["id"]),
        company_id=str(row["company_id"]),
        agent_id=str(row["agent_id"]),
        agent_version_id=str(row["agent_version_id"]) if row.get("agent_version_id") else None,
        test_type=str(row.get("test_type") or "simulated"),
        sarvam_attempt_id=row.get("sarvam_attempt_id"),
        sarvam_run_id=row.get("sarvam_run_id"),
        test_phone_reference=row.get("test_phone_reference"),
        status=str(row.get("status") or "initiated"),
        result=sanitize_provider_payload(dict(row.get("result") or {})),
        created_by=str(row["created_by"]) if row.get("created_by") else None,
        created_at=row.get("created_at"),
    )


def _row_to_deployment(row: Dict[str, Any]) -> DeploymentRecord:
    return DeploymentRecord(
        id=str(row["id"]),
        company_id=str(row["company_id"]),
        agent_id=str(row["agent_id"]),
        agent_version_id=str(row["agent_version_id"]) if row.get("agent_version_id") else None,
        campaign_id=str(row["campaign_id"]) if row.get("campaign_id") else None,
        sarvam_deployment_id=row.get("sarvam_deployment_id"),
        sarvam_agent_id=row.get("sarvam_agent_id"),
        sarvam_version_id=row.get("sarvam_version_id"),
        deployment_type=str(row.get("deployment_type") or "inbound"),
        deployment_name=str(row["deployment_name"]),
        status=str(row.get("status") or "draft"),
        sync_status=str(row.get("sync_status") or "pending"),
        channel_config=sanitize_provider_payload(dict(row.get("channel_config") or {})),
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


class VoiceOperationsService:
    """Phase 5 REST operations for Testing, Deployments, Campaigns, Cohorts, and Analytics."""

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
                detail="Agent is a local Lucid draft without a linked Sarvam app_id.",
            )
        return agent.external_agent_id

    # ------------------------------------------------------------------
    # Simulated & Real Phone Test Calls
    # ------------------------------------------------------------------
    async def list_test_suites(self, company_id: str, agent_id: str) -> List[Dict[str, Any]]:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        try:
            return await self.sarvam.list_test_suites(app_id=ext_id)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    async def run_simulated_test(
        self,
        *,
        company_id: str,
        user_id: str,
        agent_id: str,
        req: SimulatedTestRequest,
    ) -> TestCallRecord:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        try:
            run_data = await self.sarvam.run_simulated_eval(
                test_suite_id=req.test_suite_id,
                app_id=ext_id,
                app_version=req.app_version,
            )
        except SarvamAPIError as exc:
            self._log_rest_op(
                company_id=company_id,
                user_id=user_id,
                agent_id=agent_id,
                agent_version_id=req.agent_version_id,
                operation="run_simulated_test",
                status="failed",
                error_message=str(exc),
            )
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        run_id = str(run_data.get("run_id") or run_data.get("id") or "") or None
        try:
            resp = (
                supabase.table("voice_agent_test_calls")
                .insert(
                    {
                        "company_id": company_id,
                        "agent_id": agent_id,
                        "agent_version_id": req.agent_version_id,
                        "test_type": "simulated",
                        "sarvam_run_id": run_id,
                        "status": str(run_data.get("status") or "running").lower(),
                        "result": run_data,
                        "created_by": user_id,
                    }
                )
                .execute()
            )
        except Exception as exc:
            _raise_builder_db_error(exc, "run_simulated_test", company_id)

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            agent_id=agent_id,
            agent_version_id=req.agent_version_id,
            operation="run_simulated_test",
            status="success",
            metadata={"run_id": run_id},
        )
        return _row_to_test_call(resp.data[0])

    async def place_phone_test_call(
        self,
        *,
        company_id: str,
        user_id: str,
        agent_id: str,
        req: PhoneTestCallRequest,
    ) -> TestCallRecord:
        if not req.confirm_call:
            raise HTTPException(
                status_code=400,
                detail="Explicit confirmation (confirm_call=true) is required to place a real phone test call.",
            )

        agent = self.voice_service.get_agent(company_id, agent_id)
        ext_id = self._require_external_agent_id(company_id, agent_id)
        effective_version = req.app_version if req.app_version is not None else agent.external_version
        masked_refs = ", ".join(mask_phone_number(p) for p in req.phone_numbers)

        try:
            call_res = await self.sarvam.place_phone_test_call(
                app_id=ext_id,
                phone_numbers=req.phone_numbers,
                app_version=effective_version,
                app_variables=req.app_variables,
            )
        except SarvamAPIError as exc:
            self._log_rest_op(
                company_id=company_id,
                user_id=user_id,
                agent_id=agent_id,
                agent_version_id=req.agent_version_id,
                operation="place_phone_test_call",
                status="failed",
                error_message=str(exc),
                metadata={"phones": masked_refs},
            )
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        raw_attempt = call_res.get("attempt_id") or call_res.get("id")
        if not raw_attempt and isinstance(call_res.get("items"), list) and call_res["items"]:
            first = call_res["items"][0]
            if isinstance(first, dict):
                raw_attempt = first.get("attempt_id") or first.get("id")
        attempt_id = str(raw_attempt).strip() if raw_attempt else None

        row_payload = {
            "company_id": company_id,
            "agent_id": agent_id,
            "agent_version_id": req.agent_version_id,
            "test_type": "phone",
            "sarvam_attempt_id": attempt_id,
            "test_phone_reference": masked_refs,
            "status": "initiated",
            "result": call_res,
            "created_by": user_id,
        }
        try:
            resp = supabase.table("voice_agent_test_calls").insert(row_payload).execute()
        except Exception as exc:
            if "23505" in str(exc) or "uq_voice_agent_test_calls_attempt" in str(exc):
                # Sarvam may return a shared/app-level id on batch calls; persist safely without failing the call record
                row_payload["sarvam_attempt_id"] = None
                try:
                    resp = supabase.table("voice_agent_test_calls").insert(row_payload).execute()
                except Exception as exc2:
                    _raise_builder_db_error(exc2, "place_phone_test_call", company_id)
            else:
                _raise_builder_db_error(exc, "place_phone_test_call", company_id)

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            agent_id=agent_id,
            agent_version_id=req.agent_version_id,
            operation="place_phone_test_call",
            status="success",
            metadata={"attempt_id": attempt_id, "phones": masked_refs},
        )
        return _row_to_test_call(resp.data[0])

    def list_test_calls(self, company_id: str, agent_id: str) -> List[TestCallRecord]:
        self.voice_service.get_agent(company_id, agent_id)
        try:
            resp = (
                supabase.table("voice_agent_test_calls")
                .select("*")
                .eq("company_id", company_id)
                .eq("agent_id", agent_id)
                .order("created_at", desc=True)
                .execute()
            )
        except Exception as exc:
            _raise_builder_db_error(exc, "list_test_calls", company_id)
        return [_row_to_test_call(r) for r in (resp.data or [])]

    # ------------------------------------------------------------------
    # Inbound Deployments
    # ------------------------------------------------------------------
    async def create_deployment(
        self,
        *,
        company_id: str,
        user_id: str,
        agent_id: str,
        req: CreateDeploymentRequest,
    ) -> DeploymentRecord:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        sarvam_payload: Dict[str, Any] = {
            "name": req.deployment_name,
            "app_id": ext_id,
            "app_version": req.app_version,
            "connection_configs": req.connection_configs,
        }
        if req.inbound_config is not None:
            sarvam_payload["inbound_config"] = req.inbound_config
        if req.webhook_config is not None:
            sarvam_payload["webhook_config"] = req.webhook_config

        try:
            remote = await self.sarvam.create_deployment(sarvam_payload)
        except SarvamAPIError as exc:
            self._log_rest_op(
                company_id=company_id,
                user_id=user_id,
                agent_id=agent_id,
                operation="create_deployment",
                status="failed",
                error_message=str(exc),
            )
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        dep_id = str(remote.get("deployment_id") or remote.get("id") or "") or None
        try:
            resp = (
                supabase.table("voice_agent_deployments")
                .insert(
                    {
                        "company_id": company_id,
                        "agent_id": agent_id,
                        "agent_version_id": req.agent_version_id,
                        "sarvam_deployment_id": dep_id,
                        "sarvam_agent_id": ext_id,
                        "sarvam_version_id": req.app_version,
                        "deployment_type": "inbound",
                        "deployment_name": req.deployment_name,
                        "status": str(remote.get("status") or "active").lower(),
                        "sync_status": "synced",
                        "channel_config": sanitize_provider_payload(
                            {"connection_configs": req.connection_configs}
                        ),
                        "created_by": user_id,
                    }
                )
                .execute()
            )
        except Exception as exc:
            _raise_builder_db_error(exc, "create_deployment", company_id)

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            agent_id=agent_id,
            operation="create_deployment",
            status="success",
            metadata={"sarvam_deployment_id": dep_id},
        )
        return _row_to_deployment(resp.data[0])

    def list_deployments(self, company_id: str, agent_id: Optional[str] = None) -> List[DeploymentRecord]:
        try:
            q = supabase.table("voice_agent_deployments").select("*").eq("company_id", company_id)
            if agent_id:
                q = q.eq("agent_id", agent_id)
            resp = q.order("created_at", desc=True).execute()
        except Exception as exc:
            _raise_builder_db_error(exc, "list_deployments", company_id)
        return [_row_to_deployment(r) for r in (resp.data or [])]

    async def update_deployment_status(
        self,
        *,
        company_id: str,
        user_id: str,
        deployment_id: str,
        action: Literal["active", "paused"],
    ) -> DeploymentRecord:
        try:
            existing = (
                supabase.table("voice_agent_deployments")
                .select("*")
                .eq("company_id", company_id)
                .eq("id", deployment_id)
                .maybe_single()
                .execute()
            )
        except Exception as exc:
            _raise_builder_db_error(exc, "get_deployment", company_id)

        if not existing.data:
            raise HTTPException(status_code=404, detail="Deployment not found")

        sarvam_dep_id = existing.data.get("sarvam_deployment_id")
        if sarvam_dep_id:
            try:
                await self.sarvam.update_deployment_status(sarvam_dep_id, action)
            except SarvamAPIError as exc:
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        resp = (
            supabase.table("voice_agent_deployments")
            .update({"status": action, "sync_status": "synced"})
            .eq("id", deployment_id)
            .eq("company_id", company_id)
            .execute()
        )
        return _row_to_deployment(resp.data[0])

    # ------------------------------------------------------------------
    # Outbound Campaign Creation, Lifecycle & Cohorts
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
                detail="Explicit confirmation (confirm_launch=true) is required before creating a live campaign.",
            )

        ext_id = self._require_external_agent_id(company_id, agent_id)
        app_config: Dict[str, Any] = {
            "app_type": "agent",
            "app_id": ext_id,
            "app_version": req.app_version,
            "attempts_per_second": req.attempts_per_second,
            "connection_configs": req.connection_configs,
            "retry_config": req.retry_config,
        }
        if req.webhook_config is not None:
            app_config["webhook_config"] = req.webhook_config

        payload = {
            "name": req.name,
            "description": req.description,
            "start_timestamp": req.start_timestamp,
            "end_timestamp": req.end_timestamp,
            "allowed_schedule": req.allowed_schedule,
            "app_config": app_config,
        }

        try:
            detail = await self.sarvam.create_campaign(payload)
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
        c_resp = (
            supabase.table("outbound_campaigns")
            .upsert(camp_row, on_conflict="company_id,provider,sarvam_campaign_id")
            .execute()
        )
        local_camp_id = c_resp.data[0]["id"] if c_resp.data else None

        supabase.table("voice_agent_deployments").insert(
            {
                "company_id": company_id,
                "agent_id": agent_id,
                "agent_version_id": req.agent_version_id,
                "campaign_id": local_camp_id,
                "sarvam_agent_id": ext_id,
                "sarvam_version_id": req.app_version,
                "deployment_type": "outbound",
                "deployment_name": detail.name,
                "status": detail.status if detail.status in ("draft", "active", "paused", "ended", "cancelled", "failed") else "active",
                "sync_status": "synced",
                "channel_config": sanitize_provider_payload({"connection_configs": req.connection_configs}),
                "created_by": user_id,
            }
        ).execute()

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            agent_id=agent_id,
            operation="create_outbound_campaign",
            status="success",
            metadata={"sarvam_campaign_id": detail.campaign_id},
        )
        return {"campaign": detail, "local_campaign_id": local_camp_id}

    async def stream_cohort_to_campaign(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        req: StreamCohortRequest,
    ) -> Dict[str, Any]:
        # Verify campaign belongs to company_id in Supabase
        camp = await self.voice_service.get_campaign(company_id, campaign_id)
        try:
            res = await self.sarvam.stream_cohort_users(
                campaign_id=camp.campaign_id,
                name=req.name,
                users=req.users,
            )
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        self._log_rest_op(
            company_id=company_id,
            user_id=user_id,
            operation="stream_cohort_users",
            status="success",
            metadata={"sarvam_campaign_id": camp.campaign_id, "user_count": len(req.users)},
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
