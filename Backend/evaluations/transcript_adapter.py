from __future__ import annotations

import asyncio
import logging
import random
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from security.pii_firewall import _CARD_CANDIDATE_RE, _HARD_PII_PATTERNS, _luhn_check
from services.voice.sanitizer import mask_phone_number, sanitize_webhook_payload, scrub_pii_text
from services.voice.sarvam_service import SarvamAPIError, SarvamService
from utils.supabase_client import supabase_admin

from evaluations.models import NormalizedConversation, NormalizedTurn

logger = logging.getLogger(__name__)

_PII_VARIABLE_KEYS = frozenset(
    {
        "user_identifier",
        "recipient_phone",
        "user_phone_number",
        "agent_phone_number",
        "phone",
        "phone_number",
        "mobile",
        "email",
        "email_address",
        "user_contact",
        "user_contact_masked",
        "user_contact_hashed",
        "bot_contact_identifier",
        "audio_url",
    }
)

_EMAIL_DETECT_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_DETECT_RE = re.compile(r"(?:\+\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?)?\d{3,5}[-.\s]?\d{4,5}\b")


def sanitize_text_for_eval(text: str) -> Tuple[str, bool]:
    """Scrub emails, phone numbers, and hard PII/secrets from text before sending to DeepEval/Gemini."""
    if not text:
        return "", False

    had_pii = bool(_EMAIL_DETECT_RE.search(text) or _PHONE_DETECT_RE.search(text))
    cleaned = scrub_pii_text(text)

    for _, pattern, replacement in _HARD_PII_PATTERNS:
        if pattern.search(cleaned):
            had_pii = True
            cleaned = pattern.sub(replacement, cleaned)

    def _replace_card(match: re.Match) -> str:
        digits = re.sub(r"\D", "", match.group(0))
        if _luhn_check(digits):
            return "[REDACTED_CARD]"
        return match.group(0)

    cleaned = _CARD_CANDIDATE_RE.sub(_replace_card, cleaned)
    return cleaned, had_pii


def sanitize_variables_for_eval(variables: Any, *, _depth: int = 0) -> Tuple[Dict[str, Any], bool]:
    """Recursively sanitize agent variables so no phone/email/user_identifier reaches Gemini."""
    if _depth > 10 or not isinstance(variables, dict):
        return {}, False

    had_pii = False
    sanitized: Dict[str, Any] = {}
    for k, v in variables.items():
        key_str = str(k)
        norm_key = key_str.strip().lower()
        if norm_key in _PII_VARIABLE_KEYS:
            if v is not None and str(v).strip():
                had_pii = True
            sanitized[key_str] = "[REDACTED_PII]" if "phone" not in norm_key else mask_phone_number(str(v or ""))
        elif isinstance(v, dict):
            sub, sub_pii = sanitize_variables_for_eval(v, _depth=_depth + 1)
            had_pii = had_pii or sub_pii
            sanitized[key_str] = sub
        elif isinstance(v, list):
            new_list = []
            for item in v:
                if isinstance(item, dict):
                    sub, sub_pii = sanitize_variables_for_eval(item, _depth=_depth + 1)
                    had_pii = had_pii or sub_pii
                    new_list.append(sub)
                elif isinstance(item, str):
                    txt, txt_pii = sanitize_text_for_eval(item)
                    had_pii = had_pii or txt_pii
                    new_list.append(txt)
                else:
                    new_list.append(item)
            sanitized[key_str] = new_list
        elif isinstance(v, str):
            txt, txt_pii = sanitize_text_for_eval(v)
            had_pii = had_pii or txt_pii
            sanitized[key_str] = txt
        else:
            sanitized[key_str] = v

    return sanitized, had_pii


def _normalize_role(raw_role: Any) -> str:
    role = str(raw_role or "").strip().lower()
    if role in ("assistant", "agent", "bot", "ai", "model"):
        return "assistant"
    if role in ("user", "candidate", "caller", "customer", "human", "employee"):
        return "user"
    if role == "system":
        return "system"
    return "user"


def normalize_turns(raw_transcript: Any) -> Tuple[List[NormalizedTurn], List[str], bool]:
    """Normalize Sarvam `messages` or Lucid `interaction_transcript` into ordered NormalizedTurns."""
    turns: List[NormalizedTurn] = []
    warnings: List[str] = []
    had_pii = False

    items: Any = raw_transcript
    if isinstance(raw_transcript, dict):
        items = (
            raw_transcript.get("messages")
            or raw_transcript.get("turns")
            or raw_transcript.get("transcript")
            or []
        )

    if isinstance(items, list):
        for idx, item in enumerate(items, start=1):
            if isinstance(item, dict):
                raw_text = (
                    item.get("content")
                    or item.get("text")
                    or item.get("en_text")
                    or item.get("indic_text")
                    or item.get("message")
                    or ""
                )
                text_str = str(raw_text).strip()
                if not text_str:
                    warnings.append("empty_turn_skipped")
                    continue
                clean_text, turn_pii = sanitize_text_for_eval(text_str)
                had_pii = had_pii or turn_pii
                turn_id_raw = item.get("turn_id")
                try:
                    turn_id = int(turn_id_raw) if turn_id_raw is not None else idx
                except (TypeError, ValueError):
                    turn_id = idx
                turns.append(
                    NormalizedTurn(
                        turn_id=turn_id,
                        role=_normalize_role(item.get("role") or item.get("speaker")),
                        content=clean_text,
                        language_name=item.get("language_name"),
                        timestamp=item.get("timestamp") or item.get("created_at"),
                    )
                )
            elif isinstance(item, str) and item.strip():
                clean_text, turn_pii = sanitize_text_for_eval(item.strip())
                had_pii = had_pii or turn_pii
                turns.append(NormalizedTurn(turn_id=idx, role="user", content=clean_text))
            else:
                warnings.append("malformed_turn_skipped")
    elif isinstance(items, str) and items.strip():
        for idx, line in enumerate(items.splitlines(), start=1):
            clean = line.strip()
            if not clean:
                continue
            role = "user"
            content = clean
            if ":" in clean:
                prefix, rest = clean.split(":", 1)
                if prefix.strip().lower() in ("assistant", "agent", "bot", "user", "caller", "candidate"):
                    role = _normalize_role(prefix)
                    content = rest.strip()
            clean_text, turn_pii = sanitize_text_for_eval(content)
            had_pii = had_pii or turn_pii
            turns.append(NormalizedTurn(turn_id=idx, role=role, content=clean_text))
    else:
        warnings.append("empty_transcript")

    if not turns and "empty_transcript" not in warnings:
        warnings.append("empty_transcript")
    elif len(turns) == 1:
        warnings.append("single_turn_only")

    turns.sort(key=lambda t: t.turn_id)
    return turns, list(dict.fromkeys(warnings)), had_pii


_PLACEHOLDER_STRINGS = frozenset({"none", "null", "n/a", "na", "not stated", "not available", "unavailable", "-"})


def _extract_summary_from_variables(variables: Dict[str, Any]) -> Optional[str]:
    for key in ("call_summary", "screening_summary", "summary", "interaction_summary", "executive_summary"):
        val = variables.get(key)
        if isinstance(val, str):
            cleaned = val.strip()
            if cleaned and cleaned.lower() not in _PLACEHOLDER_STRINGS:
                return cleaned
    return None


class TranscriptAdapter:
    """Retrieves and normalizes voice transcripts from Lucid DB or Sarvam Analytics API."""

    def __init__(self, sarvam_service: Optional[SarvamService] = None) -> None:
        self.sarvam = sarvam_service or SarvamService()

    def from_sarvam_payload(
        self,
        *,
        interaction: Dict[str, Any],
        transcript_payload: Dict[str, Any],
        agent_id: str,
        agent_name: Optional[str] = None,
        campaign_name: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> NormalizedConversation:
        """Build a sanitized NormalizedConversation from Sarvam API interaction + transcript payloads."""
        interaction_id = str(interaction.get("interaction_id") or interaction.get("id") or "").strip()
        raw_vars = interaction.get("agent_variables") if isinstance(interaction.get("agent_variables"), dict) else {}
        sanitized_vars, vars_pii = sanitize_variables_for_eval(raw_vars)
        turns, warnings, turns_pii = normalize_turns(transcript_payload)

        raw_summary = _extract_summary_from_variables(sanitized_vars)
        clean_summary, summary_pii = sanitize_text_for_eval(raw_summary or "")

        duration_raw = interaction.get("duration_in_seconds") or interaction.get("duration")
        try:
            duration = float(duration_raw) if duration_raw is not None else None
        except (TypeError, ValueError):
            duration = None

        return NormalizedConversation(
            interaction_id=interaction_id,
            attempt_id=interaction.get("attempt_id"),
            company_id=company_id,
            agent_id=agent_id,
            agent_name=agent_name or agent_id,
            campaign_id=interaction.get("campaign_id"),
            campaign_name=campaign_name,
            completion_status=interaction.get("completion_status") or (
                "completed" if len(turns) >= 2 else "partial"
            ),
            connectivity_status=interaction.get("connectivity_status"),
            duration_seconds=duration,
            ended_by=interaction.get("ended_by"),
            failure_reason=interaction.get("failure_reason"),
            language_name=interaction.get("language_name"),
            turns=turns,
            call_summary=clean_summary or None,
            extracted_variables=sanitized_vars,
            initial_variables={},
            source="sarvam_api",
            transcription_warnings=warnings,
            raw_pii_detected=vars_pii or turns_pii or summary_pii,
        )

    def from_execution_row(
        self,
        row: Dict[str, Any],
        *,
        agent_id: Optional[str] = None,
        agent_name: Optional[str] = None,
        campaign_name: Optional[str] = None,
    ) -> NormalizedConversation:
        """Build a sanitized NormalizedConversation from a `voiceagent_call_executions` DB row."""
        sanitized_row = sanitize_webhook_payload(row)
        raw_vars: Dict[str, Any] = {}
        for k in ("final_agent_variables", "output_agent_variables"):
            if isinstance(sanitized_row.get(k), dict):
                raw_vars.update(sanitized_row[k])

        sanitized_vars, vars_pii = sanitize_variables_for_eval(raw_vars)
        initial_vars, init_pii = sanitize_variables_for_eval(sanitized_row.get("initial_agent_variables") or {})
        turns, warnings, turns_pii = normalize_turns(sanitized_row.get("interaction_transcript"))

        raw_summary = _extract_summary_from_variables(sanitized_vars)
        clean_summary, summary_pii = sanitize_text_for_eval(raw_summary or "")

        duration_raw = row.get("duration_seconds")
        try:
            duration = float(duration_raw) if duration_raw is not None else None
        except (TypeError, ValueError):
            duration = None

        return NormalizedConversation(
            interaction_id=str(row.get("interaction_id") or row.get("attempt_id") or row.get("id") or ""),
            execution_id=str(row.get("id")) if row.get("id") else None,
            attempt_id=row.get("attempt_id"),
            company_id=str(row.get("company_id")) if row.get("company_id") else None,
            agent_id=agent_id,
            agent_name=agent_name,
            campaign_id=str(row.get("sarvam_campaign_id") or row.get("outbound_campaign_id") or "") or None,
            campaign_name=campaign_name,
            completion_status=row.get("completion_status"),
            connectivity_status=row.get("connectivity_status"),
            duration_seconds=duration,
            failure_reason=row.get("failure_reason"),
            turns=turns,
            call_summary=clean_summary or None,
            extracted_variables=sanitized_vars,
            initial_variables=initial_vars,
            source="database",
            transcription_warnings=warnings,
            raw_pii_detected=vars_pii or init_pii or turns_pii or summary_pii,
        )

    async def load_interaction(
        self,
        *,
        interaction_id: str,
        app_id: Optional[str] = None,
        company_id: Optional[str] = None,
    ) -> NormalizedConversation:
        """Load a single interaction from Lucid DB first, falling back to Sarvam Analytics API."""
        q = supabase_admin.table("voiceagent_call_executions").select("*").eq("interaction_id", interaction_id)
        if company_id:
            q = q.eq("company_id", company_id)
        resp = q.limit(1).execute()
        row = (resp.data or [None])[0]

        if row and row.get("interaction_transcript"):
            return self.from_execution_row(row)

        if not app_id and row:
            camp_id = row.get("outbound_campaign_id")
            if camp_id:
                c_resp = (
                    supabase_admin.table("outbound_campaigns")
                    .select("sarvam_agent_id, campaign_name")
                    .eq("id", camp_id)
                    .limit(1)
                    .execute()
                )
                if c_resp.data:
                    app_id = c_resp.data[0].get("sarvam_agent_id")

        if not app_id:
            raise ValueError(
                f"Cannot fetch transcript for interaction_id={interaction_id} without app_id when DB transcript is empty."
            )

        transcript_payload = await self.sarvam.get_interaction_transcript(app_id=app_id, interaction_id=interaction_id)
        if row:
            conv = self.from_execution_row(row, agent_id=app_id)
            turns, warnings, turns_pii = normalize_turns(transcript_payload)
            conv.turns = turns
            conv.transcription_warnings = warnings
            conv.raw_pii_detected = conv.raw_pii_detected or turns_pii
            conv.source = "sarvam_api"
            return conv

        # Also fetch interaction metadata from Sarvam if not in DB
        interactions_res = await self.sarvam.list_interactions(app_id=app_id, limit=100)
        matched_it = next(
            (
                it
                for it in (interactions_res.get("items") or [])
                if str(it.get("interaction_id") or it.get("id") or "") == interaction_id
            ),
            {"interaction_id": interaction_id},
        )
        return self.from_sarvam_payload(
            interaction=matched_it,
            transcript_payload=transcript_payload,
            agent_id=app_id,
            company_id=company_id,
        )

    @staticmethod
    def _extract_message_count(it: Dict[str, Any]) -> Optional[int]:
        raw = (
            it.get("num_messages")
            if it.get("num_messages") is not None
            else (
                it.get("message_count")
                if it.get("message_count") is not None
                else (it.get("turns_count") if it.get("turns_count") is not None else it.get("messages_count"))
            )
        )
        return int(raw or 0) if raw is not None else None

    async def list_eligible_interactions(
        self,
        *,
        app_id: str,
        campaign_id: Optional[str] = None,
        min_messages: int = 2,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        max_scan: int = 2000,
    ) -> List[Dict[str, Any]]:
        """Scan Sarvam interactions for an agent/campaign and return eligible metadata items."""
        eligible: List[Dict[str, Any]] = []
        offset = 0
        page_size = 100

        while len(eligible) < max_scan:
            res = await self.sarvam.list_interactions(
                app_id=app_id,
                start_datetime=start_datetime,
                end_datetime=end_datetime,
                offset=offset,
                limit=page_size,
            )
            items = res.get("items") or []
            if not items:
                break
            for it in items:
                if campaign_id and str(it.get("campaign_id") or "") != campaign_id:
                    continue
                msg_count = self._extract_message_count(it)
                if msg_count is not None and msg_count < min_messages:
                    continue
                eligible.append(it)
                if len(eligible) >= max_scan:
                    break
            if len(items) < page_size:
                break
            offset += page_size

        return eligible

    async def load_sarvam_batch(
        self,
        *,
        app_id: str,
        campaign_id: Optional[str] = None,
        limit: int = 30,
        min_messages: int = 2,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        company_id: Optional[str] = None,
        selection_mode: str = "latest",
        offset: int = 0,
        sample_percent: Optional[float] = None,
        exclude_interaction_ids: Optional[Set[str]] = None,
    ) -> List[NormalizedConversation]:
        """Fetch completed historical interactions from Sarvam API according to selection_mode and normalize them."""
        collected: List[Dict[str, Any]] = []

        if selection_mode == "latest" and offset == 0 and not exclude_interaction_ids and not sample_percent:
            scan_offset = 0
            page_size = min(100, max(limit * 2, 50))
            while len(collected) < limit:
                res = await self.sarvam.list_interactions(
                    app_id=app_id,
                    start_datetime=start_datetime,
                    end_datetime=end_datetime,
                    offset=scan_offset,
                    limit=page_size,
                )
                items = res.get("items") or []
                if not items:
                    break
                for it in items:
                    if campaign_id and str(it.get("campaign_id") or "") != campaign_id:
                        continue
                    msg_count = self._extract_message_count(it)
                    if msg_count is not None and msg_count < min_messages:
                        continue
                    collected.append(it)
                    if len(collected) >= limit:
                        break
                if len(items) < page_size:
                    break
                scan_offset += page_size
        else:
            pool = await self.list_eligible_interactions(
                app_id=app_id,
                campaign_id=campaign_id,
                min_messages=min_messages,
                start_datetime=start_datetime,
                end_datetime=end_datetime,
            )
            if exclude_interaction_ids:
                pool = [
                    it
                    for it in pool
                    if str(it.get("interaction_id") or it.get("id") or "").strip() not in exclude_interaction_ids
                ]

            if not pool:
                return []

            target_limit = limit
            if sample_percent is not None and sample_percent > 0:
                target_limit = min(100, max(1, round(len(pool) * sample_percent / 100.0)))

            if selection_mode == "random_sample":
                collected = random.sample(pool, min(target_limit, len(pool)))
            elif selection_mode == "even_spread":
                k = min(target_limit, len(pool))
                if k == len(pool):
                    collected = pool
                elif k == 1:
                    collected = [pool[0]]
                else:
                    step = (len(pool) - 1) / (k - 1)
                    indices = [round(i * step) for i in range(k)]
                    collected = [pool[idx] for idx in indices]
            else:
                collected = pool[offset : offset + target_limit]

        # Check Supabase voiceagent_call_executions first to avoid unnecessary Sarvam API calls
        collected_ids = [
            str(it.get("interaction_id") or it.get("id") or "").strip()
            for it in collected
            if str(it.get("interaction_id") or it.get("id") or "").strip()
        ]
        db_rows_by_id: Dict[str, Dict[str, Any]] = {}
        if collected_ids:
            try:
                db_q = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select("*")
                    .in_("interaction_id", collected_ids)
                )
                if company_id:
                    db_q = db_q.eq("company_id", company_id)
                db_resp = db_q.execute()
                for row in db_resp.data or []:
                    row_iid = str(row.get("interaction_id") or "").strip()
                    if row_iid:
                        db_rows_by_id[row_iid] = row
            except Exception as exc:
                logger.debug("Supabase batch lookup failed, falling back to Sarvam: %s", exc)

        conversations: List[NormalizedConversation] = []
        sarvam_fetch_count = 0
        for it in collected:
            iid = str(it.get("interaction_id") or it.get("id") or "").strip()
            if not iid:
                continue

            db_row = db_rows_by_id.get(iid)
            if db_row and db_row.get("interaction_transcript"):
                conversations.append(self.from_execution_row(db_row, agent_id=app_id))
                continue

            if sarvam_fetch_count > 0:
                await asyncio.sleep(0.25)
            sarvam_fetch_count += 1

            transcript_payload: Dict[str, Any] = {"messages": []}
            for attempt in range(4):
                try:
                    transcript_payload = await self.sarvam.get_interaction_transcript(
                        app_id=app_id, interaction_id=iid
                    )
                    break
                except SarvamAPIError as exc:
                    is_rate_limit = getattr(exc, "status_code", None) == 429 or "rate limit" in str(exc).lower()
                    if is_rate_limit and attempt < 3:
                        delay = 1.5 * (2 ** attempt)
                        logger.info(
                            "Sarvam rate limit hit for %s (attempt %d/3); retrying in %.1fs",
                            iid,
                            attempt + 1,
                            delay,
                        )
                        await asyncio.sleep(delay)
                        continue
                    logger.warning("Failed to fetch Sarvam transcript for %s: %s", iid, exc)
                    break
            conversations.append(
                self.from_sarvam_payload(
                    interaction=it,
                    transcript_payload=transcript_payload,
                    agent_id=app_id,
                    company_id=company_id,
                )
            )
        return conversations
