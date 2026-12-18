from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator

from utils.supabase_client import supabase, supabase_admin
from .sanitizer import mask_phone_number, sanitize_provider_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_reports_service import _extract_gemini_report, _extract_summary_fields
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
        try:
            agent = self.voice_service.get_agent(company_id, agent_id)
            ext_id = agent.external_agent_id
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            # Fallback for companies accessing a globally-synced campaign via voice_agent_access
            ext_id = self._resolve_assigned_external_agent_id(company_id, agent_id)
            if not ext_id:
                raise

        if not ext_id or ext_id.startswith("lucid-draft-"):
            raise HTTPException(
                status_code=400,
                detail="Agent is a local draft without a linked external app_id.",
            )
        return ext_id

    def _resolve_assigned_external_agent_id(self, company_id: str, agent_id: str) -> Optional[str]:
        try:
            access_resp = (
                supabase_admin.table("voice_agent_access")
                .select("campaign_id")
                .eq("company_id", company_id)
                .eq("access_type", "company")
                .eq("is_active", True)
                .execute()
            )
            assigned_campaign_ids = [
                str(r["campaign_id"]) for r in (access_resp.data or []) if r.get("campaign_id")
            ]
            if not assigned_campaign_ids:
                return None

            camp_resp = (
                supabase_admin.table("outbound_campaigns")
                .select("sarvam_campaign_id, agent_id, external_agent_id")
                .in_("sarvam_campaign_id", assigned_campaign_ids)
                .execute()
            )
            for row in camp_resp.data or []:
                ext = str(row.get("external_agent_id") or "").strip()
                internal = str(row.get("agent_id") or "").strip()
                if agent_id == ext or (internal and agent_id == internal):
                    return ext or None
        except Exception as exc:
            logger.warning("Failed to resolve assigned external_agent_id=%s company_id=%s: %s", agent_id, company_id, exc)
        return None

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
            res = await self.sarvam.list_interactions(
                app_id=ext_id,
                start_datetime=start_datetime,
                end_datetime=end_datetime,
                offset=offset,
                limit=limit,
            )
            return self._enrich_interactions(company_id=company_id, ext_id=ext_id, res=res)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    @staticmethod
    def _normalize_phone_key(raw: Any) -> str:
        digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
        return digits[-10:] if len(digits) >= 10 else digits

    @staticmethod
    def _compute_duration_seconds(item: Dict[str, Any]) -> Optional[float]:
        for key in ("duration_seconds", "duration_sec", "call_duration_seconds", "duration"):
            val = item.get(key)
            if val is not None and val != "":
                try:
                    return float(val)
                except (TypeError, ValueError):
                    pass
        start_raw = item.get("start_datetime") or item.get("start_time") or item.get("attempted_at")
        end_raw = item.get("end_datetime") or item.get("end_time") or item.get("ended_at")
        if start_raw and end_raw:
            try:
                s_dt = datetime.fromisoformat(str(start_raw).replace("Z", "+00:00"))
                e_dt = datetime.fromisoformat(str(end_raw).replace("Z", "+00:00"))
                diff = (e_dt - s_dt).total_seconds()
                if diff >= 0:
                    return diff
            except Exception:
                pass
        return None

    def _enrich_interactions(self, *, company_id: str, ext_id: str, res: Dict[str, Any]) -> Dict[str, Any]:
        items = res.get("items")
        if not isinstance(items, list):
            items = res.get("interactions")
        if not isinstance(items, list) or not items:
            return res

        by_user_id: Dict[str, str] = {}
        by_phone: Dict[str, str] = {}
        try:
            u_rows = (
                supabase_admin.table("users")
                .select("user_id, name, phone")
                .limit(2000)
                .execute()
                .data
                or []
            )
            for u in u_rows:
                name = str(u.get("name") or "").strip()
                if not name:
                    continue
                if u.get("user_id"):
                    by_user_id[str(u["user_id"])] = name
                pk = self._normalize_phone_key(u.get("phone"))
                if pk:
                    by_phone[pk] = name
        except Exception as exc:
            logger.debug("User lookup in _enrich_interactions failed: %s", exc)

        interaction_ids = [
            str(it.get("interaction_id") or it.get("id") or "").strip()
            for it in items
            if isinstance(it, dict) and (it.get("interaction_id") or it.get("id"))
        ]
        executions_by_iid: Dict[str, Dict[str, Any]] = {}
        if interaction_ids:
            try:
                ex_rows = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select(
                        "id, company_id, interaction_id, attempt_id, sarvam_campaign_id, "
                        "completion_status, connectivity_status, executed_at, created_at, "
                        "duration_seconds, recipient_name, recipient_phone, "
                        "final_agent_variables, output_agent_variables"
                    )
                    .in_("interaction_id", interaction_ids)
                    .execute()
                    .data
                    or []
                )
                # Prefer rows matching the requested company_id
                ex_rows.sort(key=lambda r: 0 if str(r.get("company_id") or "") == company_id else 1)
                for ex in ex_rows:
                    iid = str(ex.get("interaction_id") or "").strip()
                    if not iid or iid in executions_by_iid:
                        continue
                    summary, outcome, evaluation = _extract_summary_fields(ex)
                    gemini_report = _extract_gemini_report(ex, summary, outcome)
                    executions_by_iid[iid] = {
                        "id": str(ex.get("id") or iid),
                        "interaction_id": iid,
                        "agent_name": ext_id,
                        "direction": "outbound",
                        "created_at": ex.get("executed_at") or ex.get("created_at"),
                        "duration_seconds": ex.get("duration_seconds"),
                        "status": str(ex.get("completion_status") or "completed"),
                        "connectivity_status": ex.get("connectivity_status"),
                        "campaign_name": ex.get("sarvam_campaign_id"),
                        "recipient_name": ex.get("recipient_name"),
                        "recipient_phone": ex.get("recipient_phone"),
                        "summary": summary,
                        "outcome": outcome,
                        "gemini_report": gemini_report,
                        "output_variables": ex.get("output_agent_variables") or ex.get("final_agent_variables") or {},
                        "evaluation": evaluation,
                        "has_report": bool(summary or (isinstance(gemini_report, dict) and any(gemini_report.values()))),
                    }
            except Exception as exc:
                logger.debug("Call execution lookup in _enrich_interactions failed: %s", exc)

            # Fallback to voiceagent_webhook_events for interactions without a persisted execution summary/variables
            missing_or_incomplete = [
                iid
                for iid in interaction_ids
                if iid not in executions_by_iid
                or (
                    not executions_by_iid[iid].get("summary")
                    and not executions_by_iid[iid].get("output_variables")
                )
            ]
            if missing_or_incomplete:
                try:
                    ev_rows = (
                        supabase_admin.table("voiceagent_webhook_events")
                        .select("id, interaction_id, attempt_id, sarvam_campaign_id, processing_status, received_at, payload")
                        .in_("interaction_id", missing_or_incomplete)
                        .execute()
                        .data
                        or []
                    )
                    for ev in ev_rows:
                        iid = str(ev.get("interaction_id") or "").strip()
                        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
                        if not iid or not payload:
                            continue
                        summary, outcome, evaluation = _extract_summary_fields(payload)
                        gemini_report = _extract_gemini_report(payload, summary, outcome)
                        out_vars = payload.get("output_agent_variables") or payload.get("final_agent_variables") or {}
                        existing = executions_by_iid.get(iid)
                        if existing:
                            if not existing.get("summary") and summary:
                                existing["summary"] = summary
                            if not existing.get("outcome") and outcome:
                                existing["outcome"] = outcome
                            if not existing.get("output_variables") and out_vars:
                                existing["output_variables"] = out_vars
                            if not existing.get("evaluation") and evaluation:
                                existing["evaluation"] = evaluation
                            if isinstance(gemini_report, dict) and any(gemini_report.values()):
                                existing["gemini_report"] = gemini_report
                            existing["has_report"] = bool(
                                existing.get("summary")
                                or (isinstance(existing.get("gemini_report"), dict) and any(existing["gemini_report"].values()))
                            )
                        else:
                            executions_by_iid[iid] = {
                                "id": f"webhook:{ev.get('id')}",
                                "interaction_id": iid,
                                "agent_name": ext_id,
                                "direction": "outbound",
                                "created_at": payload.get("executed_at") or payload.get("start_datetime") or ev.get("received_at"),
                                "duration_seconds": payload.get("duration"),
                                "status": str(payload.get("completion_status") or ev.get("processing_status") or "completed"),
                                "connectivity_status": payload.get("connectivity_status"),
                                "campaign_name": ev.get("sarvam_campaign_id"),
                                "summary": summary,
                                "outcome": outcome,
                                "gemini_report": gemini_report,
                                "output_variables": out_vars,
                                "evaluation": evaluation,
                                "has_report": bool(summary or (isinstance(gemini_report, dict) and any(gemini_report.values()))),
                            }
                except Exception as exc:
                    logger.debug("Webhook fallback lookup in _enrich_interactions failed: %s", exc)

        for it in items:
            if not isinstance(it, dict):
                continue
            iid = str(it.get("interaction_id") or it.get("id") or "").strip()
            ex_rep = executions_by_iid.get(iid)
            uid = str(it.get("user_identifier") or "").strip()
            phone_raw = (
                it.get("user_phone_number")
                or it.get("user_contact")
                or it.get("phone_number")
                or it.get("to_number")
                or (ex_rep.get("recipient_phone") if ex_rep else None)
            )
            pk = self._normalize_phone_key(phone_raw)
            user_name = (
                by_user_id.get(uid)
                or by_phone.get(pk)
                or (str(ex_rep["recipient_name"]).strip() if ex_rep and ex_rep.get("recipient_name") else None)
            )
            if not user_name:
                for var_key in ("output_agent_variables", "final_agent_variables", "initial_agent_variables"):
                    vars_obj = it.get(var_key)
                    if isinstance(vars_obj, dict):
                        for nk in ("user_name", "name", "full_name", "candidate_name"):
                            if vars_obj.get(nk):
                                user_name = str(vars_obj[nk]).strip()
                                break
                    if user_name:
                        break

            dur = self._compute_duration_seconds(it)
            if dur is None and ex_rep and ex_rep.get("duration_seconds") is not None:
                try:
                    dur = float(ex_rep["duration_seconds"])
                except (TypeError, ValueError):
                    pass

            it_summary, _, _ = _extract_summary_fields(it)
            call_summary = (ex_rep.get("summary") if ex_rep else None) or it_summary or None

            it["interaction_id"] = iid or it.get("interaction_id")
            if not it.get("attempted_at"):
                it["attempted_at"] = (
                    it.get("start_datetime")
                    or it.get("start_time")
                    or it.get("created_at")
                    or (ex_rep.get("created_at") if ex_rep else None)
                )
            if user_name:
                it["user_name"] = user_name
            if phone_raw:
                it["phone_number"] = str(phone_raw)
            if not it.get("status"):
                it["status"] = (ex_rep.get("status") if ex_rep else None) or "completed"
            if dur is not None:
                it["duration_seconds"] = dur
            it["call_summary"] = call_summary

            if ex_rep:
                rep_copy = dict(ex_rep)
                rep_copy["user_name"] = user_name
                rep_copy["masked_phone"] = mask_phone_number(str(phone_raw or ""))
                rep_copy.pop("recipient_name", None)
                rep_copy.pop("recipient_phone", None)
                it["has_report"] = bool(rep_copy.pop("has_report", False))
                it["report_detail"] = rep_copy
            else:
                it["has_report"] = bool(call_summary)

        return res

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
