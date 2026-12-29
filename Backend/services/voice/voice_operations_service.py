from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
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
        user_id: Optional[str] = None,
        is_super_admin: bool = False,
        is_company_admin: bool = False,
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
            return self._enrich_interactions(
                company_id=company_id,
                ext_id=ext_id,
                res=res,
                user_id=user_id,
                is_super_admin=is_super_admin,
                is_company_admin=is_company_admin,
            )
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

    def _resolve_caller_scope(
        self,
        *,
        company_id: str,
        user_id: Optional[str],
        is_super_admin: bool,
        is_company_admin: bool,
    ) -> Tuple[bool, Set[str], Set[str], Set[str], Dict[str, str], Dict[str, str]]:
        """Return (company_wide, auth_dept_ids, allowed_user_ids, allowed_phones, by_user_id, by_phone) scoped to company_id."""
        from .voice_survey_service import VoiceSurveyService

        if is_super_admin or is_company_admin or not user_id:
            company_wide = True
            auth_dept_ids: Set[str] = set()
        else:
            company_wide, auth_dept_ids = VoiceSurveyService(sarvam_service=self.sarvam)._get_manager_scope(
                company_id=company_id,
                user_id=user_id,
                is_super_admin=False,
                is_company_admin=False,
            )

        by_user_id: Dict[str, str] = {}
        by_phone: Dict[str, str] = {}
        allowed_user_ids: Set[str] = set()
        allowed_phones: Set[str] = set()
        try:
            u_rows = (
                supabase_admin.table("users")
                .select("user_id, name, phone, function_id, manager_id")
                .eq("company_id", company_id)
                .limit(2000)
                .execute()
                .data
                or []
            )
            for u in u_rows:
                uid = str(u.get("user_id") or "").strip()
                in_scope = company_wide or (
                    uid == user_id
                    or str(u.get("manager_id") or "") == user_id
                    or (u.get("function_id") and str(u["function_id"]) in auth_dept_ids)
                )
                if not in_scope:
                    continue
                if uid:
                    allowed_user_ids.add(uid)
                pk = self._normalize_phone_key(u.get("phone"))
                if pk:
                    allowed_phones.add(pk)
                name = str(u.get("name") or "").strip()
                if name:
                    if uid:
                        by_user_id[uid] = name
                    if pk:
                        by_phone[pk] = name
        except Exception as exc:
            logger.debug("User lookup in _resolve_caller_scope failed: %s", exc)

        return company_wide, auth_dept_ids, allowed_user_ids, allowed_phones, by_user_id, by_phone

    def _enrich_interactions(
        self,
        *,
        company_id: str,
        ext_id: str,
        res: Dict[str, Any],
        user_id: Optional[str] = None,
        is_super_admin: bool = False,
        is_company_admin: bool = False,
    ) -> Dict[str, Any]:
        items_key = "items" if isinstance(res.get("items"), list) else "interactions"
        items = res.get(items_key)
        if not isinstance(items, list) or not items:
            return res

        company_wide, auth_dept_ids, allowed_user_ids, allowed_phones, by_user_id, by_phone = (
            self._resolve_caller_scope(
                company_id=company_id,
                user_id=user_id,
                is_super_admin=is_super_admin,
                is_company_admin=is_company_admin,
            )
        )

        interaction_ids = [
            str(it.get("interaction_id") or it.get("id") or "").strip()
            for it in items
            if isinstance(it, dict) and (it.get("interaction_id") or it.get("id"))
        ]
        attempt_ids = [
            str(it.get("attempt_id") or "").strip()
            for it in items
            if isinstance(it, dict) and it.get("attempt_id")
        ]
        user_identifiers = list(
            dict.fromkeys(
                str(it.get("user_identifier") or "").strip()
                for it in items
                if isinstance(it, dict) and str(it.get("user_identifier") or "").strip().startswith("lucid-call-")
            )
        )
        # Also match historical rows where sanitize_webhook_payload redacted YYYYMMDD prefix in interaction_id
        redacted_iids = [
            f"[REDACTED_PHONE]/{iid.split('/', 1)[1]}"
            for iid in interaction_ids
            if "/" in iid
        ]
        lookup_iids = list(dict.fromkeys(interaction_ids + redacted_iids))
        executions_by_iid: Dict[str, Dict[str, Any]] = {}
        if lookup_iids or attempt_ids or user_identifiers:
            try:
                ex_rows: List[Dict[str, Any]] = []
                if lookup_iids:
                    ex_rows.extend(
                        supabase_admin.table("voiceagent_call_executions")
                        .select(
                            "id, company_id, interaction_id, attempt_id, user_identifier, sarvam_campaign_id, "
                            "employee_user_id, department_id, initiated_by_user_id, "
                            "completion_status, connectivity_status, executed_at, created_at, "
                            "duration_seconds, recipient_name, recipient_phone, "
                            "final_agent_variables, output_agent_variables"
                        )
                        .eq("company_id", company_id)
                        .in_("interaction_id", lookup_iids)
                        .execute()
                        .data
                        or []
                    )
                if attempt_ids:
                    ex_rows.extend(
                        supabase_admin.table("voiceagent_call_executions")
                        .select(
                            "id, company_id, interaction_id, attempt_id, user_identifier, sarvam_campaign_id, "
                            "employee_user_id, department_id, initiated_by_user_id, "
                            "completion_status, connectivity_status, executed_at, created_at, "
                            "duration_seconds, recipient_name, recipient_phone, "
                            "final_agent_variables, output_agent_variables"
                        )
                        .eq("company_id", company_id)
                        .in_("attempt_id", attempt_ids)
                        .execute()
                        .data
                        or []
                    )
                if user_identifiers:
                    ex_rows.extend(
                        supabase_admin.table("voiceagent_call_executions")
                        .select(
                            "id, company_id, interaction_id, attempt_id, user_identifier, sarvam_campaign_id, "
                            "employee_user_id, department_id, initiated_by_user_id, "
                            "completion_status, connectivity_status, executed_at, created_at, "
                            "duration_seconds, recipient_name, recipient_phone, "
                            "final_agent_variables, output_agent_variables"
                        )
                        .eq("company_id", company_id)
                        .in_("user_identifier", user_identifiers)
                        .execute()
                        .data
                        or []
                    )
                # Index by exact interaction_id, real interaction_id for [REDACTED_PHONE]/suffix, attempt_id, and user_identifier
                iid_by_suffix = {iid.split("/", 1)[1]: iid for iid in interaction_ids if "/" in iid}
                iid_by_attempt = {
                    str(it.get("attempt_id") or "").strip(): str(it.get("interaction_id") or it.get("id") or "").strip()
                    for it in items
                    if isinstance(it, dict) and it.get("attempt_id") and (it.get("interaction_id") or it.get("id"))
                }
                iid_by_ident = {
                    str(it.get("user_identifier") or "").strip(): str(it.get("interaction_id") or it.get("id") or "").strip()
                    for it in items
                    if isinstance(it, dict) and it.get("user_identifier") and (it.get("interaction_id") or it.get("id"))
                }
                for ex in ex_rows:
                    raw_iid = str(ex.get("interaction_id") or "").strip()
                    att_id = str(ex.get("attempt_id") or "").strip()
                    u_ident = str(ex.get("user_identifier") or "").strip()
                    canonical_iid = raw_iid
                    if raw_iid.startswith("[REDACTED_PHONE]/") and raw_iid.split("/", 1)[1] in iid_by_suffix:
                        canonical_iid = iid_by_suffix[raw_iid.split("/", 1)[1]]
                    elif att_id and att_id in iid_by_attempt:
                        canonical_iid = iid_by_attempt[att_id]
                    elif u_ident and u_ident in iid_by_ident:
                        canonical_iid = iid_by_ident[u_ident]
                    if not canonical_iid or canonical_iid in executions_by_iid:
                        continue
                    summary, outcome, evaluation = _extract_summary_fields(ex)
                    gemini_report = _extract_gemini_report(ex, summary, outcome)
                    executions_by_iid[canonical_iid] = {
                        "id": str(ex.get("id") or canonical_iid),
                        "interaction_id": canonical_iid,
                        "company_id": ex.get("company_id"),
                        "employee_user_id": ex.get("employee_user_id"),
                        "department_id": ex.get("department_id"),
                        "initiated_by_user_id": ex.get("initiated_by_user_id"),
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
                        .select("id, company_id, interaction_id, attempt_id, sarvam_campaign_id, processing_status, received_at, payload")
                        .eq("company_id", company_id)
                        .in_("interaction_id", missing_or_incomplete)
                        .execute()
                        .data
                        or []
                    )
                    ev_attempt_ids = [
                        str(ev.get("attempt_id") or "").strip()
                        for ev in ev_rows
                        if ev.get("attempt_id")
                    ]
                    ev_user_idents = [
                        str((ev.get("payload") or {}).get("user_identifier") or "").strip()
                        for ev in ev_rows
                        if isinstance(ev.get("payload"), dict) and (ev.get("payload") or {}).get("user_identifier")
                    ]
                    ev_exec_by_att: Dict[str, Dict[str, Any]] = {}
                    ev_exec_by_ident: Dict[str, Dict[str, Any]] = {}
                    if ev_attempt_ids:
                        for ex in (
                            supabase_admin.table("voiceagent_call_executions")
                            .select("attempt_id, user_identifier, recipient_name, recipient_phone")
                            .eq("company_id", company_id)
                            .in_("attempt_id", list(dict.fromkeys(ev_attempt_ids)))
                            .execute()
                            .data
                            or []
                        ):
                            if ex.get("attempt_id"):
                                ev_exec_by_att[str(ex["attempt_id"]).strip()] = ex
                    if ev_user_idents:
                        for ex in (
                            supabase_admin.table("voiceagent_call_executions")
                            .select("attempt_id, user_identifier, recipient_name, recipient_phone")
                            .eq("company_id", company_id)
                            .in_("user_identifier", list(dict.fromkeys(ev_user_idents)))
                            .execute()
                            .data
                            or []
                        ):
                            if ex.get("user_identifier"):
                                ev_exec_by_ident[str(ex["user_identifier"]).strip()] = ex

                    for ev in ev_rows:
                        iid = str(ev.get("interaction_id") or "").strip()
                        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
                        if not iid or not payload:
                            continue
                        summary, outcome, evaluation = _extract_summary_fields(payload)
                        gemini_report = _extract_gemini_report(payload, summary, outcome)
                        out_vars = payload.get("output_agent_variables") or payload.get("final_agent_variables") or {}
                        matched_ev_exec = (
                            ev_exec_by_att.get(str(ev.get("attempt_id") or "").strip())
                            or ev_exec_by_ident.get(str(payload.get("user_identifier") or "").strip())
                        )
                        ev_rec_name = (
                            str(matched_ev_exec["recipient_name"]).strip()
                            if matched_ev_exec and matched_ev_exec.get("recipient_name")
                            else None
                        )
                        if not ev_rec_name:
                            for vk in ("output_agent_variables", "final_agent_variables", "initial_agent_variables"):
                                vobj = payload.get(vk)
                                if isinstance(vobj, dict):
                                    for nk in ("user_name", "name", "full_name", "candidate_name"):
                                        if vobj.get(nk):
                                            ev_rec_name = str(vobj[nk]).strip()
                                            break
                                if ev_rec_name:
                                    break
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
                            if not existing.get("recipient_name") and ev_rec_name:
                                existing["recipient_name"] = ev_rec_name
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
                                "recipient_name": ev_rec_name,
                                "recipient_phone": (matched_ev_exec.get("recipient_phone") if matched_ev_exec else None) or payload.get("user_phone_number"),
                                "summary": summary,
                                "outcome": outcome,
                                "gemini_report": gemini_report,
                                "output_variables": out_vars,
                                "evaluation": evaluation,
                                "has_report": bool(summary or (isinstance(gemini_report, dict) and any(gemini_report.values()))),
                            }
                except Exception as exc:
                    logger.debug("Webhook fallback lookup in _enrich_interactions failed: %s", exc)

        # Fallback lookup of recipient_name from voiceagent_call_executions by phone (for bulk Excel uploads
        # where interaction_id/attempt_id/user_identifier wasn't returned or matched)
        exec_name_by_campaign_phone: Dict[Tuple[str, str], str] = {}
        exec_name_by_phone: Dict[str, str] = {}
        unresolved_phones: Set[str] = set()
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
            if not pk:
                continue
            if not (by_user_id.get(uid) or (ex_rep and ex_rep.get("recipient_name"))):
                unresolved_phones.add(str(phone_raw).strip())
                unresolved_phones.add(pk)
                if len(pk) == 10 and pk.isdigit():
                    unresolved_phones.add(f"+91{pk}")
                    unresolved_phones.add(f"91{pk}")
        if unresolved_phones:
            try:
                phone_exec_rows = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select("sarvam_campaign_id, recipient_phone, recipient_name, created_at")
                    .eq("company_id", company_id)
                    .in_("recipient_phone", list(unresolved_phones))
                    .order("created_at", desc=True)
                    .limit(500)
                    .execute()
                    .data
                    or []
                )
                for pex in phone_exec_rows:
                    rname = str(pex.get("recipient_name") or "").strip()
                    rpk = self._normalize_phone_key(pex.get("recipient_phone"))
                    scid = str(pex.get("sarvam_campaign_id") or "").strip()
                    if not rname or not rpk:
                        continue
                    if scid and (scid, rpk) not in exec_name_by_campaign_phone:
                        exec_name_by_campaign_phone[(scid, rpk)] = rname
                    if rpk not in exec_name_by_phone:
                        exec_name_by_phone[rpk] = rname
            except Exception as exc:
                logger.debug("Phone fallback lookup in _enrich_interactions failed: %s", exc)

        filtered_items: List[Dict[str, Any]] = []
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

            # Enforce company + caller scope isolation
            if not is_super_admin and user_id is not None:
                if ex_rep and ex_rep.get("company_id"):
                    in_scope = company_wide or (
                        str(ex_rep.get("employee_user_id") or "") in allowed_user_ids
                        or str(ex_rep.get("initiated_by_user_id") or "") == user_id
                        or (ex_rep.get("department_id") and str(ex_rep["department_id"]) in auth_dept_ids)
                    )
                else:
                    in_scope = (uid in allowed_user_ids) or (bool(pk) and pk in allowed_phones)
                if not in_scope:
                    continue

            camp_key = str(it.get("campaign_id") or (ex_rep.get("campaign_name") if ex_rep else None) or "").strip()
            user_name = (
                by_user_id.get(uid)
                or (str(ex_rep["recipient_name"]).strip() if ex_rep and ex_rep.get("recipient_name") else None)
                or (
                    ((exec_name_by_campaign_phone.get((camp_key, pk)) if camp_key else None) or exec_name_by_phone.get(pk))
                    if pk
                    else None
                )
                or by_phone.get(pk)
            )
            if not user_name:
                var_sources = [
                    it.get("output_agent_variables"),
                    it.get("final_agent_variables"),
                    it.get("initial_agent_variables"),
                    ex_rep.get("output_variables") if ex_rep else None,
                ]
                for vars_obj in var_sources:
                    if isinstance(vars_obj, dict):
                        for nk in ("user_name", "name", "full_name", "candidate_name"):
                            if vars_obj.get(nk):
                                user_name = str(vars_obj[nk]).strip()
                                break
                    if user_name:
                        break
            if not user_name and pk:
                user_name = (
                    (exec_name_by_campaign_phone.get((camp_key, pk)) if camp_key else None)
                    or exec_name_by_phone.get(pk)
                )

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

            filtered_items.append(it)

        res[items_key] = filtered_items
        return res

    def _verify_interaction_access(
        self,
        *,
        company_id: str,
        interaction_id: str,
        user_id: Optional[str],
        is_super_admin: bool,
        is_company_admin: bool,
    ) -> None:
        if is_super_admin or not user_id:
            return
        company_wide, auth_dept_ids, allowed_user_ids, _allowed_phones, _by_uid, _by_phone = (
            self._resolve_caller_scope(
                company_id=company_id,
                user_id=user_id,
                is_super_admin=False,
                is_company_admin=is_company_admin,
            )
        )
        ex_rows = (
            supabase_admin.table("voiceagent_call_executions")
            .select("company_id, employee_user_id, department_id, initiated_by_user_id")
            .eq("company_id", company_id)
            .eq("interaction_id", interaction_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if ex_rows:
            ex = ex_rows[0]
            if company_wide:
                return
            if (
                str(ex.get("employee_user_id") or "") in allowed_user_ids
                or str(ex.get("initiated_by_user_id") or "") == user_id
                or (ex.get("department_id") and str(ex["department_id"]) in auth_dept_ids)
            ):
                return
            raise HTTPException(status_code=403, detail="Forbidden: interaction outside your scope.")

    async def get_agent_transcript(
        self,
        *,
        company_id: str,
        agent_id: str,
        interaction_id: str,
        user_id: Optional[str] = None,
        is_super_admin: bool = False,
        is_company_admin: bool = False,
    ) -> Dict[str, Any]:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        self._verify_interaction_access(
            company_id=company_id,
            interaction_id=interaction_id,
            user_id=user_id,
            is_super_admin=is_super_admin,
            is_company_admin=is_company_admin,
        )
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
        user_id: Optional[str] = None,
        is_super_admin: bool = False,
        is_company_admin: bool = False,
    ) -> bytes:
        ext_id = self._require_external_agent_id(company_id, agent_id)
        self._verify_interaction_access(
            company_id=company_id,
            interaction_id=interaction_id,
            user_id=user_id,
            is_super_admin=is_super_admin,
            is_company_admin=is_company_admin,
        )
        try:
            audio = await self.sarvam.get_interaction_recording(app_id=ext_id, interaction_id=interaction_id)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
        if audio is None:
            raise HTTPException(status_code=404, detail="Recording not found for this interaction")
        return audio
