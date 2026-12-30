from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple
from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator, model_validator

from utils.supabase_client import supabase_admin
from .sanitizer import mask_phone_number, sanitize_provider_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_access_service import VoiceAccessService

logger = logging.getLogger(__name__)

_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")

_EXECUTION_COOLDOWN_SECONDS = 15.0
_recent_executions: Dict[str, float] = {}


class OutboundRecipient(BaseModel):
    phone_number: str = Field(..., min_length=7, max_length=24)
    name: Optional[str] = Field(default=None, max_length=120)
    user_identifier: Optional[str] = Field(default=None, max_length=120)
    app_variables: Dict[str, str] = Field(default_factory=dict)

    @field_validator("phone_number")
    @classmethod
    def _validate_e164(cls, value: str) -> str:
        cleaned = re.sub(r"[\s\-()]+", "", str(value or "").strip())
        if re.fullmatch(r"\d{10}", cleaned):
            cleaned = f"+91{cleaned}"
        elif re.fullmatch(r"91\d{10}", cleaned):
            cleaned = f"+{cleaned}"
        if not _E164_RE.match(cleaned):
            raise ValueError(
                f"Phone number '{mask_phone_number(cleaned)}' must be a valid 10-digit number or E.164 format (e.g. 9876543210 or +919876543210)"
            )
        return cleaned


class OutboundCampaignExecuteRequest(BaseModel):
    cohort_name: str = Field(..., min_length=1, max_length=200)
    recipients: List[OutboundRecipient] = Field(..., min_length=1, max_length=500)
    confirm_execution: bool = Field(
        ...,
        description="Explicit confirmation required before triggering an outbound calling batch.",
    )


class VoiceExperienceCampaignCard(BaseModel):
    id: str
    campaign_id: str
    name: str
    description: Optional[str] = None
    category: str
    status: str
    agent_name: Optional[str] = None
    agent_role: Optional[str] = None
    supported_languages: List[str] = Field(default_factory=list)
    estimated_duration_minutes: Optional[int] = None
    difficulty: Optional[str] = None
    is_execution_ready: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class VoiceExperienceOverview(BaseModel):
    total_available_campaigns: int = 0
    active_campaigns: int = 0
    ready_for_execution: int = 0
    recently_added: int = 0


class VoiceExperienceListResponse(BaseModel):
    items: List[VoiceExperienceCampaignCard] = Field(default_factory=list)
    overview: VoiceExperienceOverview


class VoiceExperienceCampaignDetail(VoiceExperienceCampaignCard):
    business_context: Optional[str] = None
    primary_objective: Optional[str] = None
    target_persona: Optional[str] = None
    expected_scenario: Optional[str] = None
    communication_style: Optional[str] = None
    voice_characteristics: Optional[str] = None
    agent_introduction: Optional[str] = None
    timezone: Optional[str] = None
    starts_at: Optional[str] = None
    ends_at: Optional[str] = None
    schedule_summary: Optional[str] = None
    execution_notes: List[str] = Field(default_factory=list)


class OutboundCampaignExecuteResponse(BaseModel):
    campaign_id: str
    campaign_name: str
    cohort_name: str
    recipient_count: int
    status: str
    executed_at: str
    message: str
    provider_response: Dict[str, Any] = Field(default_factory=dict)


class CampaignExecutionAnalyticsResponse(BaseModel):
    campaign_id: str
    campaign_status: str
    interactions: List[Dict[str, Any]] = Field(default_factory=list)
    total_interactions: int = 0


class CallLogItem(BaseModel):
    id: str
    company_id: str
    company_name: Optional[str] = None
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None
    agent_id: Optional[str] = None
    interaction_id: Optional[str] = None
    cohort_id: Optional[str] = None
    status: str = "completed"
    attempted_at: Optional[str] = None
    end_time: Optional[str] = None
    duration_seconds: Optional[float] = None
    language: Optional[str] = None
    message_count: Optional[int] = None
    avg_agent_latency: Optional[float] = None
    avg_user_latency: Optional[float] = None
    user_name: Optional[str] = None
    user_contact: Optional[str] = None
    has_report: bool = False
    raw: Dict[str, Any] = Field(default_factory=dict)


class CallLogListResponse(BaseModel):
    items: List[CallLogItem] = Field(default_factory=list)
    total: int = 0


class VoiceScenarioCriterion(BaseModel):
    name: str
    description: str = ""
    weight: float = 0


class VoiceScenarioRecord(BaseModel):
    scenario_id: Optional[str] = None
    campaign_id: str
    sarvam_campaign_id: str
    title: str
    description: Optional[str] = None
    learner_brief: str = ""
    ai_role: str = "AI Voice Agent"
    user_role: str = "Team Member / Caller"
    ai_personality: Optional[str] = None
    simulation_rules: str = ""
    evaluation_criteria: List[VoiceScenarioCriterion] = Field(default_factory=list)
    difficulty: Optional[str] = None
    tone: str = "Neutral"
    max_duration_minutes: int = 10
    configured_voice: Optional[str] = None
    voice_options: List[Dict[str, str]] = Field(default_factory=list)
    supported_languages: List[str] = Field(default_factory=list)
    agent_name: Optional[str] = None
    is_call_ready: bool = False
    user_phone: Optional[str] = None
    masked_user_phone: Optional[str] = None


class VoiceScenarioUpsertRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=256)
    description: Optional[str] = None
    learner_brief: str = ""
    ai_role: str = Field(default="AI Voice Agent", min_length=1, max_length=200)
    user_role: str = Field(default="Team Member / Caller", min_length=1, max_length=200)
    ai_personality: Optional[str] = None
    simulation_rules: str = ""
    evaluation_criteria: List[VoiceScenarioCriterion] = Field(default_factory=list)
    difficulty: str = Field(default="Medium", pattern="^(Easy|Medium|Hard)$")
    tone: str = Field(default="Neutral", min_length=1, max_length=64)
    max_duration_minutes: int = Field(default=10, ge=1, le=60)


class PracticeCallStartRequest(BaseModel):
    phone_number: Optional[str] = Field(default=None, min_length=7, max_length=24)
    user_identifier: Optional[str] = Field(default=None, max_length=120)
    users: Optional[List[OutboundRecipient]] = Field(default=None, max_length=500)
    cohort_name: Optional[str] = Field(default=None, max_length=200)
    confirm_call: bool = True
    selected_voice: Optional[str] = None

    @field_validator("phone_number")
    @classmethod
    def _validate_e164(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = re.sub(r"[\s\-()]+", "", str(value or "").strip())
        if re.fullmatch(r"\d{10}", cleaned):
            cleaned = f"+91{cleaned}"
        elif re.fullmatch(r"91\d{10}", cleaned):
            cleaned = f"+{cleaned}"
        if not _E164_RE.match(cleaned):
            raise ValueError(
                f"Phone number '{mask_phone_number(cleaned)}' must be a valid 10-digit number or E.164 format (e.g. 9876543210 or +919876543210)"
            )
        return cleaned

    @model_validator(mode="after")
    def _require_recipient(self) -> "PracticeCallStartRequest":
        if not self.confirm_call:
            return self
        return self


class CohortUserStatus(BaseModel):
    user_phone_number: str
    user_identifier: Optional[str] = None
    status: str
    reason: Optional[str] = None


class PracticeCallStartResponse(BaseModel):
    attempt_id: Optional[str] = None
    cohort_id: Optional[str] = None
    campaign_id: str
    agent_name: str
    status: str
    masked_phone: str
    started_at: str
    message: str
    user_results: List[CohortUserStatus] = Field(default_factory=list)


class PracticeCallStatusResponse(BaseModel):
    attempt_id: str
    interaction_id: Optional[str] = None
    campaign_id: str
    status: str
    provider_status: Optional[str] = None
    duration_seconds: Optional[int] = None
    language: Optional[str] = None
    summary: Optional[str] = None
    outcome: Optional[str] = None
    transcript_turns: List[Dict[str, str]] = Field(default_factory=list)


def _infer_category(name: str, description: Optional[str], metadata: Dict[str, Any]) -> str:
    explicit = metadata.get("category") or metadata.get("use_case")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip()
    text = f"{name} {description or ''}".lower()
    if any(k in text for k in ("feedback", "survey", "nps", "review")):
        return "Customer Feedback"
    if any(k in text for k in ("reserv", "table", "booking", "appointment", "schedule")):
        return "Scheduling & Reservations"
    if any(k in text for k in ("sales", "lead", "qualif", "demo", "pitch")):
        return "Sales & Lead Qualification"
    if any(k in text for k in ("support", "helpdesk", "ticket", "lobby", "assistant")):
        return "Customer Support"
    if any(k in text for k in ("screen", "interview", "onboard", "hr", "candidate")):
        return "Screening & Onboarding"
    if any(k in text for k in ("retention", "renew", "churn")):
        return "Customer Retention"
    return "Outbound Voice Campaign"


def _safe_agent_fields(agent_config: Dict[str, Any], agent_metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Extract user-safe agent metadata; never expose system_prompt or credentials."""
    lang_cfg = agent_config.get("language_config") if isinstance(agent_config.get("language_config"), dict) else {}
    langs: List[str] = []
    if isinstance(lang_cfg.get("supported_languages"), list):
        langs = [str(l) for l in lang_cfg["supported_languages"] if l]
    elif lang_cfg.get("initial_language_name"):
        langs = [str(lang_cfg["initial_language_name"])]
    elif isinstance(agent_config.get("supported_languages"), list):
        langs = [str(l) for l in agent_config["supported_languages"] if l]
    elif agent_config.get("language"):
        langs = [str(agent_config["language"])]

    greeting_cfg = agent_config.get("greeting_config") if isinstance(agent_config.get("greeting_config"), dict) else {}
    intro = greeting_cfg.get("intro_message") or agent_config.get("intro_message") or agent_config.get("greeting")

    conv_cfg = agent_config.get("conversation_config") if isinstance(agent_config.get("conversation_config"), dict) else {}
    max_sec = conv_cfg.get("max_interaction_time_seconds") or agent_config.get("max_interaction_time_seconds")
    est_mins: Optional[int] = None
    if isinstance(max_sec, (int, float)) and max_sec > 0:
        est_mins = max(1, round(float(max_sec) / 60.0))

    voice_cfg = agent_config.get("voice_config") if isinstance(agent_config.get("voice_config"), dict) else {}
    voice_char: Optional[str] = None
    if voice_cfg.get("voice_name") or voice_cfg.get("speaker"):
        voice_char = str(voice_cfg.get("voice_name") or voice_cfg.get("speaker"))

    role = agent_metadata.get("role") or agent_config.get("role") or agent_config.get("description")
    style = agent_metadata.get("communication_style") or agent_config.get("tone")

    return {
        "supported_languages": langs,
        "agent_introduction": str(intro) if intro else None,
        "estimated_duration_minutes": est_mins,
        "voice_characteristics": voice_char,
        "agent_role": str(role) if role else None,
        "communication_style": str(style) if style else None,
    }


class VoiceExperienceService:
    """User-facing Outbound Campaign Distribution & Execution service."""

    def __init__(
        self,
        access_service: Optional[VoiceAccessService] = None,
        sarvam_service: Optional[SarvamService] = None,
    ):
        self.access_service = access_service or VoiceAccessService()
        self.sarvam = sarvam_service or SarvamService()

    def _load_agent_map(self, agent_ids: List[str]) -> Dict[str, Dict[str, Any]]:
        clean_ids = [aid for aid in agent_ids if aid]
        if not clean_ids:
            return {}
        try:
            resp = (
                supabase_admin.table("outbound_agents")
                .select("id, external_agent_id, external_agent_name, external_version, agent_config, agent_metadata")
                .in_("id", clean_ids)
                .execute()
            )
            return {str(r["id"]): r for r in (resp.data or [])}
        except Exception:
            return {}

    async def list_campaigns(
        self,
        *,
        company_id: str,
        user_id: str,
        is_developer: bool = False,
        filter_company_id: Optional[str] = None,
    ) -> VoiceExperienceListResponse:
        if not is_developer:
            if filter_company_id and filter_company_id.lower() != "all" and filter_company_id != company_id:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: cross-company access requires developer privileges.",
                )
            rows = self.access_service.resolve_user_campaign_rows(company_id=company_id, user_id=user_id)
        else:
            rows = self.access_service.resolve_developer_campaign_rows(filter_company_id=filter_company_id)

        agent_map = self._load_agent_map([str(r.get("outbound_agent_id") or "") for r in rows])

        scenario_desc_map: Dict[str, Optional[str]] = {}
        campaign_row_ids = [str(r["id"]) for r in rows if r.get("id")]
        if campaign_row_ids:
            try:
                scen_resp = (
                    supabase_admin.table("voice_agent_scenarios")
                    .select("campaign_id, description")
                    .in_("campaign_id", campaign_row_ids)
                    .execute()
                )
                for sr in scen_resp.data or []:
                    cid_key = str(sr.get("campaign_id") or "")
                    if cid_key and sr.get("description"):
                        scenario_desc_map[cid_key] = str(sr["description"])
            except Exception:
                pass

        now = datetime.now(timezone.utc)
        recent_cutoff = now - timedelta(days=7)

        cards: List[VoiceExperienceCampaignCard] = []
        recent_count = 0

        for row in rows:
            sarvam_cid = str(row.get("sarvam_campaign_id") or "")
            sarvam_aid = row.get("sarvam_agent_id")
            status = str(row.get("campaign_status") or "unknown").lower()
            if status == "ended":
                continue

            agent = agent_map.get(str(row.get("outbound_agent_id") or "")) or {}
            agent_cfg = agent.get("agent_config") or {}
            agent_meta = agent.get("agent_metadata") or {}
            safe_agent = _safe_agent_fields(agent_cfg, agent_meta)

            created_at = row.get("created_at")
            if created_at:
                try:
                    dt = datetime.fromisoformat(str(created_at).replace("Z", "+00:00"))
                    if dt >= recent_cutoff:
                        recent_count += 1
                except ValueError:
                    pass

            cards.append(
                VoiceExperienceCampaignCard(
                    id=str(row["id"]),
                    campaign_id=sarvam_cid,
                    name=str(row.get("campaign_name") or "Untitled Campaign"),
                    description=scenario_desc_map.get(str(row["id"])),
                    category=_infer_category(
                        str(row.get("campaign_name") or ""),
                        row.get("description"),
                        agent_meta,
                    ),
                    status=status,
                    agent_name=agent.get("external_agent_name"),
                    agent_role=safe_agent["agent_role"],
                    supported_languages=safe_agent["supported_languages"],
                    estimated_duration_minutes=safe_agent["estimated_duration_minutes"],
                    difficulty=str(row["difficulty"]) if row.get("difficulty") else None,
                    is_execution_ready=bool(sarvam_cid and sarvam_aid),
                    created_at=str(created_at) if created_at else None,
                    updated_at=str(row.get("updated_at")) if row.get("updated_at") else None,
                )
            )

        overview = VoiceExperienceOverview(
            total_available_campaigns=len(cards),
            active_campaigns=sum(1 for c in cards if c.status == "active"),
            ready_for_execution=sum(1 for c in cards if c.is_execution_ready),
            recently_added=recent_count,
        )
        return VoiceExperienceListResponse(items=cards, overview=overview)

    async def get_campaign_detail(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        is_developer: bool = False,
    ) -> VoiceExperienceCampaignDetail:
        if is_developer:
            row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
        else:
            row = self.access_service.verify_user_campaign_access(
                company_id=company_id, user_id=user_id, campaign_id=campaign_id
            )
        agent_map = self._load_agent_map([str(row.get("outbound_agent_id") or "")])
        agent = agent_map.get(str(row.get("outbound_agent_id") or "")) or {}
        agent_cfg = agent.get("agent_config") or {}
        agent_meta = agent.get("agent_metadata") or {}
        safe_agent = _safe_agent_fields(agent_cfg, agent_meta)
        name = str(row.get("campaign_name") or "Untitled Campaign")
        category = _infer_category(name, row.get("description"), agent_meta)

        sched = row.get("schedule_config") if isinstance(row.get("schedule_config"), dict) else {}
        tz = row.get("timezone") or sched.get("timezone")
        start_t = sched.get("allowed_start_time")
        end_t = sched.get("allowed_end_time")
        sched_parts = []
        if start_t and end_t:
            sched_parts.append(f"{start_t}–{end_t}")
        if tz:
            sched_parts.append(str(tz))

        notes = [
            "Calls are dispatched through your organization's authorized Sarvam outbound campaign.",
            "All recipient phone numbers must be provided in E.164 format (e.g. +919876543210).",
        ]
        if row.get("description"):
            notes.append(f"Campaign objective: {row['description']}")

        return VoiceExperienceCampaignDetail(
            id=str(row["id"]),
            campaign_id=str(row.get("sarvam_campaign_id") or ""),
            name=name,
            description=row.get("description"),
            category=category,
            status=str(row.get("campaign_status") or "unknown").lower(),
            agent_name=agent.get("external_agent_name"),
            agent_role=safe_agent["agent_role"],
            supported_languages=safe_agent["supported_languages"],
            estimated_duration_minutes=safe_agent["estimated_duration_minutes"],
            is_execution_ready=bool(row.get("sarvam_campaign_id") and row.get("sarvam_agent_id")),
            created_at=str(row.get("created_at")) if row.get("created_at") else None,
            updated_at=str(row.get("updated_at")) if row.get("updated_at") else None,
            business_context=f"{category} outbound workflow",
            primary_objective=row.get("description") or f"Execute outbound calling for {name}.",
            target_persona=agent_meta.get("target_persona"),
            expected_scenario=row.get("description"),
            communication_style=safe_agent["communication_style"],
            voice_characteristics=safe_agent["voice_characteristics"],
            agent_introduction=safe_agent["agent_introduction"],
            timezone=str(tz) if tz else None,
            starts_at=str(row.get("starts_at")) if row.get("starts_at") else None,
            ends_at=str(row.get("ends_at")) if row.get("ends_at") else None,
            schedule_summary=" · ".join(sched_parts) if sched_parts else None,
            execution_notes=notes,
        )

    async def execute_campaign(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        req: OutboundCampaignExecuteRequest,
    ) -> OutboundCampaignExecuteResponse:
        if not req.confirm_execution:
            raise HTTPException(
                status_code=400,
                detail="Explicit confirmation (confirm_execution=true) is required to execute an outbound campaign.",
            )

        row = self.access_service.verify_user_campaign_access(
            company_id=company_id, user_id=user_id, campaign_id=campaign_id
        )
        sarvam_campaign_id = str(row.get("sarvam_campaign_id") or "").strip()
        if not sarvam_campaign_id:
            raise HTTPException(
                status_code=400,
                detail="This campaign does not have a valid external campaign ID.",
            )

        cooldown_key = f"{company_id}:{user_id}:{sarvam_campaign_id}"
        now_mono = time.monotonic()
        last_ts = _recent_executions.get(cooldown_key)
        if last_ts is not None and (now_mono - last_ts) < _EXECUTION_COOLDOWN_SECONDS:
            remaining = int(_EXECUTION_COOLDOWN_SECONDS - (now_mono - last_ts)) + 1
            raise HTTPException(
                status_code=429,
                detail=f"Outbound execution was recently triggered for this campaign. Please wait {remaining}s.",
            )

        from uuid import uuid4

        users_payload: List[Dict[str, Any]] = []
        for r in req.recipients:
            entry: Dict[str, Any] = {
                "user_phone_number": r.phone_number,
                "user_identifier": r.user_identifier or f"lucid-call-{uuid4()}",
            }
            if r.app_variables:
                entry["app_variables"] = r.app_variables
            users_payload.append(entry)

        chunk_size = 1000
        provider_res: Dict[str, Any] = {}
        try:
            for idx in range(0, len(users_payload), chunk_size):
                chunk = users_payload[idx : idx + chunk_size]
                chunk_name = (
                    req.cohort_name.strip()
                    if len(users_payload) <= chunk_size
                    else f"{req.cohort_name.strip()} (Part {idx // chunk_size + 1})"
                )
                provider_res = await self.sarvam.stream_cohort_users(
                    campaign_id=sarvam_campaign_id,
                    name=chunk_name,
                    users=chunk,
                )
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        _recent_executions[cooldown_key] = now_mono

        cohort_id = str(provider_res.get("cohort_id") or provider_res.get("id") or "").strip() or None
        try:
            supabase_admin.table("voice_agent_sync_logs").insert(
                {
                    "company_id": company_id,
                    "agent_id": row.get("outbound_agent_id"),
                    "campaign_id": str(row["id"]),
                    "cohort_id": cohort_id,
                    "operation": "execute_outbound_campaign",
                    "provider": "sarvam",
                    "transport": "rest",
                    "status": "success",
                    "metadata": sanitize_provider_payload(
                        {
                            "sarvam_campaign_id": sarvam_campaign_id,
                            "cohort_name": req.cohort_name.strip(),
                            "cohort_id": cohort_id,
                            "recipient_count": len(users_payload),
                        }
                    ),
                    "created_by": user_id,
                }
            ).execute()
        except Exception as exc:
            logger.debug("Skipping voice_agent_sync_logs execution log: %s", exc)

        return OutboundCampaignExecuteResponse(
            campaign_id=sarvam_campaign_id,
            campaign_name=str(row.get("campaign_name") or "Outbound Campaign"),
            cohort_name=req.cohort_name.strip(),
            recipient_count=len(users_payload),
            status="queued",
            executed_at=datetime.now(timezone.utc).isoformat(),
            message=f"Queued {len(users_payload)} recipient(s) into outbound campaign.",
            provider_response=provider_res,
        )

    def process_sarvam_webhook(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Persist Sarvam webhook interaction with strict company_id resolution via cohort_id."""
        cohort_id = str(payload.get("cohort_id") or "").strip() or None
        interaction_id = str(payload.get("interaction_id") or payload.get("id") or "").strip() or None
        status = str(payload.get("status") or payload.get("call_status") or "completed").lower()

        company_id: Optional[str] = None
        campaign_id: Optional[str] = None
        if cohort_id:
            try:
                match = (
                    supabase_admin.table("voice_agent_sync_logs")
                    .select("company_id, campaign_id")
                    .eq("cohort_id", cohort_id)
                    .eq("operation", "execute_outbound_campaign")
                    .limit(1)
                    .execute()
                )
                if match.data:
                    company_id = str(match.data[0]["company_id"])
                    campaign_id = match.data[0].get("campaign_id")
            except Exception as exc:
                logger.warning("Webhook cohort lookup failed: %s", exc)

        if not company_id:
            return {"accepted": True, "matched_company": False}

        try:
            supabase_admin.table("voice_agent_sync_logs").insert(
                {
                    "company_id": company_id,
                    "campaign_id": campaign_id,
                    "cohort_id": cohort_id,
                    "interaction_id": interaction_id,
                    "operation": "sarvam_webhook_interaction",
                    "provider": "sarvam",
                    "transport": "webhook",
                    "status": status,
                    "metadata": sanitize_provider_payload(payload),
                }
            ).execute()
        except Exception as exc:
            logger.warning("Failed to persist webhook interaction: %s", exc)

        return {
            "accepted": True,
            "matched_company": True,
            "company_id": company_id,
            "interaction_id": interaction_id,
        }

    async def get_campaign_executions(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        is_developer: bool = False,
        filter_company_id: Optional[str] = None,
    ) -> CampaignExecutionAnalyticsResponse:
        if is_developer:
            row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
            target_company = (
                None
                if not filter_company_id or filter_company_id.lower() == "all"
                else filter_company_id
            )
        else:
            if filter_company_id and filter_company_id.lower() != "all" and filter_company_id != company_id:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: cross-company access requires developer privileges.",
                )
            row = self.access_service.verify_user_campaign_access(
                company_id=company_id, user_id=user_id, campaign_id=campaign_id
            )
            target_company = company_id

        sarvam_campaign_id = str(row.get("sarvam_campaign_id") or "")
        sarvam_app_id = str(row.get("sarvam_agent_id") or "")
        status = str(row.get("campaign_status") or "unknown").lower()

        company_cohorts: set[str] = set()
        company_interactions: set[str] = set()
        webhook_rows: List[Dict[str, Any]] = []
        try:
            q = (
                supabase_admin.table("voice_agent_sync_logs")
                .select("company_id, cohort_id, interaction_id, operation, status, metadata, created_at")
                .eq("campaign_id", str(row["id"]))
            )
            if target_company:
                q = q.eq("company_id", target_company)
            logs = q.execute().data or []
            for lg in logs:
                if lg.get("cohort_id"):
                    company_cohorts.add(str(lg["cohort_id"]))
                if lg.get("interaction_id"):
                    company_interactions.add(str(lg["interaction_id"]))
                if lg.get("operation") == "sarvam_webhook_interaction":
                    meta = lg.get("metadata") if isinstance(lg.get("metadata"), dict) else {}
                    webhook_rows.append(
                        {
                            "interaction_id": lg.get("interaction_id"),
                            "cohort_id": lg.get("cohort_id"),
                            "company_id": lg.get("company_id"),
                            "status": lg.get("status"),
                            "attempted_at": meta.get("attempted_at") or lg.get("created_at"),
                            **meta,
                        }
                    )
        except Exception:
            pass

        interactions: List[Dict[str, Any]] = []
        if sarvam_app_id and (company_cohorts or company_interactions or (is_developer and target_company is None)):
            try:
                res = await self.sarvam.list_interactions(app_id=sarvam_app_id, limit=50)
                raw_items = res.get("items") or res.get("interactions") or []
                for item in raw_items:
                    if not isinstance(item, dict):
                        continue
                    if is_developer and target_company is None:
                        interactions.append(item)
                        continue
                    iid = str(item.get("interaction_id") or item.get("id") or "")
                    cid = str(item.get("cohort_id") or "")
                    if (iid and iid in company_interactions) or (cid and cid in company_cohorts):
                        interactions.append(item)
            except SarvamAPIError as exc:
                logger.debug("list_interactions unavailable for %s: %s", sarvam_app_id, exc)

        if not interactions and webhook_rows:
            interactions = webhook_rows

        return CampaignExecutionAnalyticsResponse(
            campaign_id=sarvam_campaign_id,
            campaign_status=status,
            interactions=interactions,
            total_interactions=len(interactions),
        )

    async def list_call_logs(
        self,
        *,
        company_id: str,
        user_id: str,
        is_developer: bool = False,
        filter_company_id: Optional[str] = None,
        campaign_id: Optional[str] = None,
    ) -> CallLogListResponse:
        """Company-segregated call logs. Developers can inspect All Companies or filter by company_id."""
        if not is_developer:
            if filter_company_id and filter_company_id.lower() != "all" and filter_company_id != company_id:
                raise HTTPException(
                    status_code=403,
                    detail="Forbidden: cross-company call logs require developer privileges.",
                )
            permitted_rows = self.access_service.resolve_user_campaign_rows(
                company_id=company_id, user_id=user_id
            )
            permitted_ids = {str(r["id"]) for r in permitted_rows}
            if campaign_id:
                permitted_ids = {cid for cid in permitted_ids if cid == campaign_id}
            if not permitted_ids:
                return CallLogListResponse(items=[], total=0)
            target_company: Optional[str] = company_id
        else:
            permitted_ids = {campaign_id} if campaign_id else set()
            target_company = (
                None
                if not filter_company_id or filter_company_id.lower() == "all"
                else filter_company_id
            )

        company_names = self.access_service._get_company_name_map()
        campaign_names: Dict[str, str] = {}
        try:
            c_rows = supabase_admin.table("outbound_campaigns").select("id, campaign_name").execute().data or []
            campaign_names = {str(r["id"]): str(r.get("campaign_name") or "") for r in c_rows}
        except Exception:
            pass

        items: List[CallLogItem] = []
        try:
            q = (
                supabase_admin.table("voice_agent_sync_logs")
                .select("*")
                .in_("operation", ["sarvam_webhook_interaction", "execute_outbound_campaign"])
                .order("created_at", desc=True)
                .limit(200)
            )
            if target_company:
                q = q.eq("company_id", target_company)
            logs = q.execute().data or []

            # Preload recipient_name from voiceagent_call_executions for logs missing user_name
            exec_name_by_iid: Dict[str, str] = {}
            exec_name_by_comp_phone: Dict[Tuple[str, str], str] = {}
            missing_iids: List[str] = []
            missing_phones: Set[str] = set()
            for lg in logs:
                meta = lg.get("metadata") if isinstance(lg.get("metadata"), dict) else {}
                if meta.get("user_name"):
                    continue
                iid_val = str(lg.get("interaction_id") or "").strip()
                if iid_val:
                    missing_iids.append(iid_val)
                ph_val = str(meta.get("user_contact") or meta.get("user_phone_number") or "").strip()
                if ph_val:
                    missing_phones.add(ph_val)
                    digits = re.sub(r"\D", "", ph_val)
                    if len(digits) == 10:
                        missing_phones.add(f"+91{digits}")

            if missing_iids or missing_phones:
                try:
                    ex_q = supabase_admin.table("voiceagent_call_executions").select(
                        "company_id, interaction_id, recipient_phone, recipient_name, created_at"
                    )
                    if target_company:
                        ex_q = ex_q.eq("company_id", target_company)
                    if missing_iids:
                        for ex in (ex_q.in_("interaction_id", list(dict.fromkeys(missing_iids))).execute().data or []):
                            rn = str(ex.get("recipient_name") or "").strip()
                            ei = str(ex.get("interaction_id") or "").strip()
                            if rn and ei:
                                exec_name_by_iid[ei] = rn
                    if missing_phones:
                        ph_q = supabase_admin.table("voiceagent_call_executions").select(
                            "company_id, recipient_phone, recipient_name, created_at"
                        )
                        if target_company:
                            ph_q = ph_q.eq("company_id", target_company)
                        for ex in (
                            ph_q.in_("recipient_phone", list(missing_phones))
                            .order("created_at", desc=True)
                            .limit(500)
                            .execute()
                            .data
                            or []
                        ):
                            rn = str(ex.get("recipient_name") or "").strip()
                            ecid = str(ex.get("company_id") or "")
                            eph = re.sub(r"\D", "", str(ex.get("recipient_phone") or ""))
                            if len(eph) == 12 and eph.startswith("91"):
                                eph = eph[2:]
                            if rn and ecid and eph and (ecid, eph) not in exec_name_by_comp_phone:
                                exec_name_by_comp_phone[(ecid, eph)] = rn
                except Exception as exc:
                    logger.debug("Call execution recipient_name lookup in list_call_logs failed: %s", exc)

            for lg in logs:
                camp_uuid = str(lg.get("campaign_id") or "") or None
                if not is_developer and (not camp_uuid or camp_uuid not in permitted_ids):
                    continue
                if campaign_id and camp_uuid != campaign_id:
                    continue
                meta = lg.get("metadata") if isinstance(lg.get("metadata"), dict) else {}
                cid = str(lg.get("company_id") or "")
                iid_val = str(lg.get("interaction_id") or "").strip()
                contact_val = meta.get("user_contact") or meta.get("user_phone_number")
                contact_digits = re.sub(r"\D", "", str(contact_val or ""))
                if len(contact_digits) == 12 and contact_digits.startswith("91"):
                    contact_digits = contact_digits[2:]
                resolved_uname = (
                    meta.get("user_name")
                    or (exec_name_by_iid.get(iid_val) if iid_val else None)
                    or (exec_name_by_comp_phone.get((cid, contact_digits)) if cid and contact_digits else None)
                )
                items.append(
                    CallLogItem(
                        id=str(lg.get("id") or ""),
                        company_id=cid,
                        company_name=company_names.get(cid, cid),
                        campaign_id=camp_uuid,
                        campaign_name=campaign_names.get(camp_uuid or "", meta.get("sarvam_campaign_id")),
                        agent_id=str(lg.get("agent_id")) if lg.get("agent_id") else None,
                        interaction_id=lg.get("interaction_id"),
                        cohort_id=lg.get("cohort_id"),
                        status=str(lg.get("status") or "queued"),
                        attempted_at=str(meta.get("attempted_at") or lg.get("created_at") or ""),
                        end_time=meta.get("end_time") or meta.get("ended_at"),
                        duration_seconds=meta.get("duration_seconds") or meta.get("duration"),
                        language=meta.get("language") or meta.get("initial_language_name"),
                        message_count=meta.get("message_count"),
                        avg_agent_latency=meta.get("avg_agent_latency"),
                        avg_user_latency=meta.get("avg_user_latency"),
                        user_name=resolved_uname,
                        user_contact=contact_val,
                        has_report=bool(meta.get("summary") or meta.get("gemini_report")),
                        raw=meta,
                    )
                )
        except Exception as exc:
            logger.debug("list_call_logs failed: %s", exc)

        return CallLogListResponse(items=items, total=len(items))

    # ------------------------------------------------------------------
    # Scenarios (voice_agent_scenarios) & 1-to-1 Calling Session
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_user_registered_phone(user_id: str) -> Optional[str]:
        """Look up and normalize the logged-in user's registered phone number from public.users."""
        try:
            resp = (
                supabase_admin.table("users")
                .select("phone")
                .eq("user_id", user_id)
                .maybe_single()
                .execute()
            )
            raw_phone = str((resp.data or {}).get("phone") or "").strip() if resp and resp.data else ""
            if not raw_phone:
                return None
            cleaned = re.sub(r"[\s\-()]+", "", raw_phone)
            if re.fullmatch(r"\d{10}", cleaned):
                cleaned = f"+91{cleaned}"
            elif re.fullmatch(r"91\d{10}", cleaned):
                cleaned = f"+{cleaned}"
            return cleaned if _E164_RE.match(cleaned) else None
        except Exception as exc:
            logger.debug("Could not resolve user registered phone: %s", exc)
            return None

    def get_campaign_scenario(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        is_developer: bool = False,
    ) -> VoiceScenarioRecord:
        if is_developer:
            row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
        else:
            row = self.access_service.verify_user_campaign_access(
                company_id=company_id, user_id=user_id, campaign_id=campaign_id
            )

        agent_map = self._load_agent_map([str(row.get("outbound_agent_id") or "")])
        agent = agent_map.get(str(row.get("outbound_agent_id") or "")) or {}
        agent_cfg = agent.get("agent_config") or {}
        agent_meta = agent.get("agent_metadata") or {}
        safe_agent = _safe_agent_fields(agent_cfg, agent_meta)

        voice_options: List[Dict[str, str]] = []
        if safe_agent["voice_characteristics"]:
            voice_options.append(
                {
                    "id": safe_agent["voice_characteristics"],
                    "name": safe_agent["voice_characteristics"],
                    "description": "Configured agent voice",
                }
            )

        scen_row: Optional[Dict[str, Any]] = None
        try:
            resp = (
                supabase_admin.table("voice_agent_scenarios")
                .select("*")
                .eq("campaign_id", str(row["id"]))
                .eq("is_active", True)
                .maybe_single()
                .execute()
            )
            scen_row = resp.data if resp and resp.data else None
        except Exception as exc:
            logger.debug("voice_agent_scenarios lookup skipped/unavailable: %s", exc)

        user_phone = self._resolve_user_registered_phone(user_id)
        masked_user_phone = mask_phone_number(user_phone) if user_phone else None

        if scen_row:
            raw_criteria = scen_row.get("evaluation_criteria") or []
            criteria = [
                VoiceScenarioCriterion(**c)
                for c in raw_criteria
                if isinstance(c, dict) and c.get("name")
            ]
            raw_vopts = scen_row.get("voice_options") or []
            if isinstance(raw_vopts, list) and raw_vopts:
                voice_options = [v for v in raw_vopts if isinstance(v, dict) and v.get("name")]

            return VoiceScenarioRecord(
                scenario_id=str(scen_row["scenario_id"]),
                campaign_id=str(row["id"]),
                sarvam_campaign_id=str(row.get("sarvam_campaign_id") or ""),
                title=str(scen_row.get("title") or row.get("campaign_name") or "Voice Scenario"),
                description=scen_row.get("description"),
                learner_brief=str(scen_row.get("learner_brief") or ""),
                ai_role=str(scen_row.get("ai_role") or safe_agent["agent_role"] or "AI Voice Agent"),
                user_role=str(scen_row.get("user_role") or "Team Member / Caller"),
                ai_personality=scen_row.get("ai_personality") or safe_agent["communication_style"],
                simulation_rules=str(scen_row.get("simulation_rules") or ""),
                evaluation_criteria=criteria,
                difficulty=str(scen_row["difficulty"]) if scen_row.get("difficulty") else (str(row["difficulty"]) if row.get("difficulty") else None),
                tone=str(scen_row.get("tone") or "Neutral"),
                max_duration_minutes=int(scen_row.get("max_duration_minutes") or 10),
                configured_voice=safe_agent["voice_characteristics"],
                voice_options=voice_options,
                supported_languages=safe_agent["supported_languages"],
                agent_name=agent.get("external_agent_name"),
                is_call_ready=bool(row.get("sarvam_agent_id")),
                user_phone=user_phone,
                masked_user_phone=masked_user_phone,
            )

        return VoiceScenarioRecord(
            scenario_id=None,
            campaign_id=str(row["id"]),
            sarvam_campaign_id=str(row.get("sarvam_campaign_id") or ""),
            title=str(row.get("campaign_name") or "Voice Scenario"),
            description=None,
            learner_brief="",
            ai_role=safe_agent["agent_role"] or agent.get("external_agent_name") or "AI Voice Agent",
            user_role="Team Member / Caller",
            ai_personality=safe_agent["communication_style"],
            simulation_rules="",
            evaluation_criteria=[],
            difficulty=str(row["difficulty"]) if row.get("difficulty") else None,
            tone="Neutral",
            max_duration_minutes=safe_agent["estimated_duration_minutes"] or 10,
            configured_voice=safe_agent["voice_characteristics"],
            voice_options=voice_options,
            supported_languages=safe_agent["supported_languages"],
            agent_name=agent.get("external_agent_name"),
            is_call_ready=bool(row.get("sarvam_agent_id")),
            user_phone=user_phone,
            masked_user_phone=masked_user_phone,
        )

    def upsert_campaign_scenario(
        self,
        *,
        campaign_id: str,
        user_id: str,
        req: VoiceScenarioUpsertRequest,
    ) -> VoiceScenarioRecord:
        row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
        payload = {
            "campaign_id": str(row["id"]),
            "title": req.title.strip(),
            "description": req.description,
            "learner_brief": req.learner_brief,
            "ai_role": req.ai_role.strip(),
            "user_role": req.user_role.strip(),
            "ai_personality": req.ai_personality,
            "simulation_rules": req.simulation_rules,
            "evaluation_criteria": [c.model_dump() for c in req.evaluation_criteria],
            "difficulty": req.difficulty,
            "tone": req.tone.strip(),
            "max_duration_minutes": req.max_duration_minutes,
            "is_active": True,
            "created_by": user_id,
        }
        try:
            existing = (
                supabase_admin.table("voice_agent_scenarios")
                .select("scenario_id")
                .eq("campaign_id", str(row["id"]))
                .maybe_single()
                .execute()
            )
            if existing and existing.data:
                supabase_admin.table("voice_agent_scenarios").update(payload).eq(
                    "scenario_id", existing.data["scenario_id"]
                ).execute()
            else:
                supabase_admin.table("voice_agent_scenarios").insert(payload).execute()
        except Exception as exc:
            msg = str(exc)
            if "PGRST205" in msg or "42P01" in msg or "does not exist" in msg:
                raise HTTPException(
                    status_code=503,
                    detail="voice_agent_scenarios table is not initialized. Please run Backend/migrations/20261210_voice_agent_scenarios.sql.",
                ) from exc
            raise HTTPException(status_code=500, detail="Failed to save voice agent scenario.") from exc

        return self.get_campaign_scenario(
            company_id=str(row.get("company_id") or ""),
            user_id=user_id,
            campaign_id=campaign_id,
            is_developer=True,
        )

    def delete_campaign_scenario(self, *, campaign_id: str) -> Dict[str, Any]:
        row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
        try:
            supabase_admin.table("voice_agent_scenarios").delete().eq(
                "campaign_id", str(row["id"])
            ).execute()
        except Exception as exc:
            msg = str(exc)
            if "PGRST205" in msg or "42P01" in msg or "does not exist" in msg:
                raise HTTPException(
                    status_code=503,
                    detail="voice_agent_scenarios table is not initialized. Please run Backend/migrations/20261210_voice_agent_scenarios.sql.",
                ) from exc
            raise HTTPException(status_code=500, detail="Failed to delete voice agent scenario.") from exc
        return {"success": True, "campaign_id": str(row["id"])}

    async def start_practice_call(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        is_developer: bool,
        req: PracticeCallStartRequest,
    ) -> PracticeCallStartResponse:
        if not req.confirm_call:
            raise HTTPException(status_code=400, detail="Explicit confirmation is required to start a call.")

        if is_developer:
            row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
        else:
            row = self.access_service.verify_user_campaign_access(
                company_id=company_id, user_id=user_id, campaign_id=campaign_id
            )

        sarvam_campaign_id = str(row.get("sarvam_campaign_id") or campaign_id).strip()
        if not sarvam_campaign_id:
            raise HTTPException(
                status_code=400,
                detail="This campaign does not have a valid external campaign ID configured.",
            )

        cooldown_key = f"call:{company_id}:{user_id}:{row['id']}"
        now_mono = time.monotonic()
        last_ts = _recent_executions.get(cooldown_key)
        if last_ts is not None and (now_mono - last_ts) < _EXECUTION_COOLDOWN_SECONDS:
            remaining = int(_EXECUTION_COOLDOWN_SECONDS - (now_mono - last_ts)) + 1
            raise HTTPException(
                status_code=429,
                detail=f"A calling session was recently initiated. Please wait {remaining}s before starting another.",
            )

        cohort_users: List[Dict[str, Any]] = []
        if req.users:
            for r in req.users:
                entry: Dict[str, Any] = {
                    "user_phone_number": r.phone_number,
                    "user_identifier": r.user_identifier or f"lucid-user-{user_id}",
                }
                if r.app_variables:
                    entry["app_variables"] = r.app_variables
                cohort_users.append(entry)
        else:
            db_phone = self._resolve_user_registered_phone(user_id)
            if not db_phone:
                raise HTTPException(
                    status_code=400,
                    detail="No valid phone number is registered on your profile in the database. Please contact your administrator.",
                )
            if req.phone_number and req.phone_number != db_phone:
                raise HTTPException(
                    status_code=403,
                    detail="Calls can only be initiated to your registered database phone number.",
                )
            cohort_users.append(
                {
                    "user_phone_number": db_phone,
                    "user_identifier": req.user_identifier or f"lucid-user-{user_id}",
                }
            )

        try:
            call_res = await self.sarvam.add_user_to_campaign_cohort(
                campaign_id=sarvam_campaign_id,
                users=cohort_users,
                cohort_name=req.cohort_name,
            )
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        _recent_executions[cooldown_key] = now_mono

        cohort_id = str(call_res.get("cohort_id") or call_res.get("id") or "").strip() or None
        cohort_status = str(call_res.get("status") or "queued").strip()
        user_results = [CohortUserStatus(**item) for item in (call_res.get("user_results") or [])]

        first_phone = cohort_users[0]["user_phone_number"]
        masked = mask_phone_number(first_phone)
        agent_map = self._load_agent_map([str(row.get("outbound_agent_id") or "")])
        agent = agent_map.get(str(row.get("outbound_agent_id") or "")) or {}
        agent_name = str(agent.get("external_agent_name") or row.get("campaign_name") or "Voice Agent")

        try:
            supabase_admin.table("voice_agent_sync_logs").insert(
                {
                    "company_id": company_id,
                    "agent_id": row.get("outbound_agent_id"),
                    "campaign_id": str(row["id"]),
                    "interaction_id": cohort_id,
                    "operation": "campaign_cohort_call",
                    "provider": "sarvam",
                    "transport": "rest",
                    "status": cohort_status,
                    "metadata": sanitize_provider_payload(
                        {
                            "cohort_id": cohort_id,
                            "masked_phone": masked,
                            "user_count": len(cohort_users),
                            "user_results": [r.model_dump() for r in user_results],
                            "selected_voice": req.selected_voice,
                        }
                    ),
                    "created_by": user_id,
                }
            ).execute()
        except Exception:
            pass

        accepted_count = sum(1 for r in user_results if r.status == "accepted")
        rejected_count = len(user_results) - accepted_count
        msg = (
            f"Added {accepted_count} recipient(s) to campaign cohort for {agent_name}."
            if rejected_count == 0
            else f"Added {accepted_count} recipient(s) to campaign cohort ({rejected_count} rejected)."
        )

        return PracticeCallStartResponse(
            attempt_id=cohort_id,
            cohort_id=cohort_id,
            campaign_id=sarvam_campaign_id,
            agent_name=agent_name,
            status=cohort_status,
            masked_phone=masked,
            started_at=datetime.now(timezone.utc).isoformat(),
            message=msg,
            user_results=user_results,
        )

    async def get_practice_call_status(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        attempt_id: str,
        is_developer: bool = False,
    ) -> PracticeCallStatusResponse:
        if is_developer:
            row = self.access_service.verify_developer_campaign_access(campaign_id=campaign_id)
        else:
            row = self.access_service.verify_user_campaign_access(
                company_id=company_id, user_id=user_id, campaign_id=campaign_id
            )

        sarvam_app_id = str(row.get("sarvam_agent_id") or "").strip()
        if not sarvam_app_id:
            raise HTTPException(status_code=400, detail="Campaign has no linked voice agent.")

        now = datetime.now(timezone.utc)
        start_dt = (now - timedelta(hours=2)).isoformat()
        end_dt = now.isoformat()

        matched_attempt: Optional[Dict[str, Any]] = None
        try:
            att_res = await self.sarvam.list_attempts(
                app_id=sarvam_app_id, start_datetime=start_dt, end_datetime=end_dt, limit=50
            )
            for item in att_res.get("items") or att_res.get("attempts") or []:
                if str(item.get("attempt_id") or item.get("id") or "") == attempt_id:
                    matched_attempt = item
                    break
        except SarvamAPIError:
            pass

        interaction_id: Optional[str] = None
        matched_int: Optional[Dict[str, Any]] = None
        try:
            int_res = await self.sarvam.list_interactions(
                app_id=sarvam_app_id, start_datetime=start_dt, end_datetime=end_dt, limit=50
            )
            for item in int_res.get("items") or int_res.get("interactions") or []:
                if (
                    str(item.get("attempt_id") or "") == attempt_id
                    or str(item.get("interaction_id") or item.get("id") or "") == attempt_id
                ):
                    matched_int = item
                    interaction_id = str(item.get("interaction_id") or item.get("id") or "") or None
                    break
        except SarvamAPIError:
            pass

        raw_st = str(
            (matched_int or {}).get("status")
            or (matched_int or {}).get("call_status")
            or (matched_attempt or {}).get("status")
            or ""
        ).lower()

        if raw_st in ("completed", "finished", "ended", "success"):
            mapped = "completed"
        elif raw_st in ("failed", "error", "errored", "unanswered", "no_answer", "busy"):
            mapped = "failed"
        elif raw_st in ("cancelled", "canceled", "aborted"):
            mapped = "cancelled"
        elif raw_st in ("in_progress", "ongoing", "active", "speaking", "connected", "answered"):
            mapped = "connected"
        else:
            mapped = "ringing"

        dur_raw = (matched_int or {}).get("duration_seconds") or (matched_attempt or {}).get("duration_seconds")
        duration_seconds = int(dur_raw) if isinstance(dur_raw, (int, float)) else None
        language = (matched_int or {}).get("language") or (matched_int or {}).get("initial_language_name")

        turns: List[Dict[str, str]] = []
        summary: Optional[str] = None
        outcome: Optional[str] = None
        if mapped == "completed" and interaction_id:
            try:
                tr = await self.sarvam.get_interaction_transcript(
                    app_id=sarvam_app_id, interaction_id=interaction_id
                )
                raw_turns = tr.get("transcript") or tr.get("messages") or tr.get("turns") or []
                if isinstance(raw_turns, list):
                    for t in raw_turns[:30]:
                        if isinstance(t, dict):
                            sp = str(t.get("speaker") or t.get("role") or "participant")
                            txt = str(t.get("text") or t.get("content") or "").strip()
                            if txt:
                                turns.append({"speaker": sp, "text": txt})
                if isinstance(tr.get("summary"), str):
                    summary = tr["summary"]
                if isinstance(tr.get("outcome"), str):
                    outcome = tr["outcome"]
            except SarvamAPIError:
                pass

        return PracticeCallStatusResponse(
            attempt_id=attempt_id,
            interaction_id=interaction_id,
            campaign_id=str(row.get("sarvam_campaign_id") or ""),
            status=mapped,
            provider_status=raw_st or None,
            duration_seconds=duration_seconds,
            language=str(language) if language else None,
            summary=summary,
            outcome=outcome,
            transcript_turns=turns,
        )
