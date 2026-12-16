from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import logging
import os
import time
from typing import Any, Dict, Optional, Tuple
from uuid import uuid4

from fastapi import HTTPException

from utils.supabase_client import supabase_admin
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_survey_service import normalize_phone_e164

logger = logging.getLogger(__name__)

_MAX_WEBHOOK_AGE_SECONDS = 300


def verify_sarvam_signature(
    *,
    raw_body: bytes,
    signature_header: Optional[str],
    timestamp_header: Optional[str],
    signing_secret: str,
    max_age_seconds: int = _MAX_WEBHOOK_AGE_SECONDS,
) -> Tuple[bool, Optional[datetime], Optional[str]]:
    """Verify Sarvam-Signature and Sarvam-Timestamp (HMAC-SHA256 over timestamp + '.' + raw_body)."""
    if not signature_header or not timestamp_header:
        return False, None, "Missing Sarvam-Signature or Sarvam-Timestamp header"

    try:
        ts_int = int(str(timestamp_header).strip())
    except ValueError:
        return False, None, "Invalid Sarvam-Timestamp header"

    now_ts = int(time.time())
    if abs(now_ts - ts_int) > max_age_seconds:
        return False, None, "Sarvam-Timestamp expired (outside 5-minute replay window)"

    delivery_dt = datetime.fromtimestamp(ts_int, tz=timezone.utc)
    signed_payload = f"{ts_int}.".encode("utf-8") + raw_body
    computed_hex = hmac.new(
        signing_secret.strip().encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    sig_clean = str(signature_header).strip()
    if sig_clean.lower().startswith("sha256="):
        sig_clean = sig_clean.split("=", 1)[1].strip()

    if not hmac.compare_digest(computed_hex.lower(), sig_clean.lower()):
        return False, delivery_dt, "Invalid Sarvam-Signature"

    return True, delivery_dt, None


class VoiceWebhookService:
    """Handles signed Sarvam webhook ingestion, deduplication, and async execution persistence."""

    def __init__(self, sarvam_service: Optional[SarvamService] = None) -> None:
        self.sarvam = sarvam_service or SarvamService()

    def ingest_sarvam_webhook(
        self,
        *,
        raw_body: bytes,
        headers: Dict[str, str],
    ) -> Tuple[Dict[str, Any], Optional[str]]:
        """Verify signature, persist idempotently in voiceagent_webhook_events, return (response, event_id)."""
        lower_headers = {k.lower(): v for k, v in headers.items() if v is not None}
        signing_secret = os.getenv("SARVAM_WEBHOOK_SIGNING_SECRET", "").strip()
        legacy_token = os.getenv("SARVAM_WEBHOOK_TOKEN", "").strip()

        signature_verified = False
        delivery_dt: Optional[datetime] = None

        if signing_secret:
            ok, delivery_dt, err_msg = verify_sarvam_signature(
                raw_body=raw_body,
                signature_header=lower_headers.get("sarvam-signature"),
                timestamp_header=lower_headers.get("sarvam-timestamp"),
                signing_secret=signing_secret,
            )
            if not ok:
                raise HTTPException(status_code=401, detail=err_msg or "Invalid webhook signature")
            signature_verified = True
        elif legacy_token:
            if not hmac.compare_digest(str(lower_headers.get("x-webhook-token") or ""), legacy_token):
                raise HTTPException(status_code=401, detail="Invalid webhook token")
            signature_verified = True

        try:
            payload = json.loads(raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Payload must be a JSON object")
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Malformed webhook JSON payload") from exc

        sarvam_campaign_id = str(payload.get("campaign_id") or "").strip() or None
        deployment_id = str(payload.get("deployment_id") or "").strip() or None
        cohort_id = str(payload.get("cohort_id") or "").strip() or None
        attempt_id = str(payload.get("attempt_id") or "").strip() or None
        interaction_id = str(payload.get("interaction_id") or payload.get("id") or "").strip() or None

        event_type = (
            "outbound_attempt"
            if sarvam_campaign_id
            else ("inbound_call" if deployment_id else "unknown")
        )
        provider_event_id = (
            str(lower_headers.get("sarvam-delivery-id") or lower_headers.get("x-sarvam-delivery-id") or "").strip()
            or None
        )
        body_digest = hashlib.sha256(raw_body).hexdigest()[:16]
        idempotency_key = f"sarvam:{event_type}:{attempt_id or interaction_id or 'na'}:{body_digest}"

        insert_row: Dict[str, Any] = {
            "provider": "sarvam",
            "event_type": event_type,
            "provider_event_id": provider_event_id,
            "idempotency_key": idempotency_key,
            "sarvam_campaign_id": sarvam_campaign_id,
            "cohort_id": cohort_id,
            "attempt_id": attempt_id,
            "interaction_id": interaction_id,
            "signature_verified": signature_verified,
            "delivery_timestamp": delivery_dt.isoformat() if delivery_dt else None,
            "processing_status": "pending",
            "retry_count": 0,
            "payload": payload,
        }

        try:
            res = supabase_admin.table("voiceagent_webhook_events").insert(insert_row).execute()
            created = (res.data or [{}])[0]
            event_id = str(created.get("id") or "")
            return {"accepted": True, "event_id": event_id, "duplicate": False}, event_id or None
        except Exception as exc:
            msg = str(exc).lower()
            if "23505" in msg or "duplicate key" in msg or "unique constraint" in msg:
                return {"accepted": True, "duplicate": True}, None
            logger.exception("Failed to persist voiceagent_webhook_events: %s", exc)
            raise HTTPException(status_code=500, detail="Failed to persist webhook event") from exc

    async def process_webhook_event(self, event_id: str) -> Dict[str, Any]:
        """Claim and process a queued voiceagent_webhook_events row asynchronously."""
        ev_resp = (
            supabase_admin.table("voiceagent_webhook_events")
            .select("*")
            .eq("id", event_id)
            .maybe_single()
            .execute()
        )
        ev = ev_resp.data if ev_resp else None
        if not ev:
            return {"ok": False, "reason": "event_not_found"}

        if ev.get("processing_status") == "processed":
            return {"ok": True, "already_processed": True}

        # Atomic claim guard: only transition pending/unmatched -> processing
        claim_resp = (
            supabase_admin.table("voiceagent_webhook_events")
            .update(
                {
                    "processing_status": "processing",
                    "claimed_at": datetime.now(timezone.utc).isoformat(),
                    "claimed_by": "arq-worker",
                }
            )
            .eq("id", event_id)
            .in_("processing_status", ["pending", "unmatched"])
            .execute()
        )
        if not (claim_resp.data or []):
            return {"ok": True, "skipped": "already_claimed_or_processed"}

        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        retry_count = int(ev.get("retry_count") or 0)

        try:
            result = await self._apply_payload_to_execution(event_id=event_id, payload=payload)
            if not result.get("matched"):
                supabase_admin.table("voiceagent_webhook_events").update(
                    {
                        "processing_status": "unmatched",
                        "retry_count": retry_count + 1,
                        "error_message": "No matching voiceagent_call_executions record found",
                    }
                ).eq("id", event_id).execute()
                return {"ok": False, "status": "unmatched"}

            # Mark processed and scrub raw PII payload
            supabase_admin.table("voiceagent_webhook_events").update(
                {
                    "processing_status": "processed",
                    "company_id": result.get("company_id"),
                    "processed_at": datetime.now(timezone.utc).isoformat(),
                    "error_message": None,
                    "payload": None,
                }
            ).eq("id", event_id).execute()
            return {"ok": True, "status": "processed", "execution_id": result.get("execution_id")}

        except Exception as exc:
            logger.exception("Error processing webhook event_id=%s: %s", event_id, exc)
            supabase_admin.table("voiceagent_webhook_events").update(
                {
                    "processing_status": "failed",
                    "retry_count": retry_count + 1,
                    "error_message": str(exc)[:500],
                }
            ).eq("id", event_id).execute()
            return {"ok": False, "status": "failed", "error": str(exc)}

    async def _apply_payload_to_execution(
        self,
        *,
        event_id: str,
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        user_identifier = str(payload.get("user_identifier") or "").strip() or None
        attempt_id = str(payload.get("attempt_id") or "").strip() or None
        interaction_id = str(payload.get("interaction_id") or payload.get("id") or "").strip() or None
        cohort_id = str(payload.get("cohort_id") or "").strip() or None
        raw_phone = str(payload.get("user_phone_number") or "").strip() or None
        norm_phone, _ = normalize_phone_e164(raw_phone)
        retry_attempt = int(payload.get("retry_attempt") or 0)

        # 1. Resolve base execution record
        base_exec: Optional[Dict[str, Any]] = None
        if user_identifier:
            r = (
                supabase_admin.table("voiceagent_call_executions")
                .select("*")
                .eq("user_identifier", user_identifier)
                .eq("retry_attempt", 0)
                .limit(1)
                .execute()
            )
            if r.data:
                base_exec = r.data[0]

        if not base_exec and attempt_id:
            r = (
                supabase_admin.table("voiceagent_call_executions")
                .select("*")
                .eq("attempt_id", attempt_id)
                .limit(1)
                .execute()
            )
            if r.data:
                base_exec = r.data[0]

        if not base_exec and interaction_id:
            r = (
                supabase_admin.table("voiceagent_call_executions")
                .select("*")
                .eq("interaction_id", interaction_id)
                .limit(1)
                .execute()
            )
            if r.data:
                base_exec = r.data[0]

        if not base_exec and cohort_id and (norm_phone or raw_phone):
            for candidate_phone in [p for p in (norm_phone, raw_phone) if p]:
                r = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select("*")
                    .eq("cohort_id", cohort_id)
                    .eq("recipient_phone", candidate_phone)
                    .eq("retry_attempt", 0)
                    .limit(1)
                    .execute()
                )
                if r.data:
                    base_exec = r.data[0]
                    break

        if not base_exec:
            return {"matched": False}

        company_id = str(base_exec["company_id"])
        resolved_user_identifier = str(base_exec["user_identifier"])
        parent_id = str(base_exec["id"]) if retry_attempt > 0 else None

        # Check existing retry_attempt row
        existing_retry = (
            supabase_admin.table("voiceagent_call_executions")
            .select("*")
            .eq("user_identifier", resolved_user_identifier)
            .eq("retry_attempt", retry_attempt)
            .maybe_single()
            .execute()
        )
        target_row = existing_retry.data if existing_retry else None
        target_exec_id = str(target_row["id"]) if target_row else (str(base_exec["id"]) if retry_attempt == 0 else str(uuid4()))

        # Archive recording into private 'voice-recordings' bucket if interaction_id present
        recording_storage_path: Optional[str] = (target_row or {}).get("recording_storage_path")
        app_id = str(payload.get("app_id") or "").strip() or None
        if interaction_id and app_id and not recording_storage_path:
            try:
                audio_bytes = await self.sarvam.get_interaction_recording(app_id=app_id, interaction_id=interaction_id)
                if audio_bytes:
                    storage_path = f"{company_id}/{target_exec_id}/{interaction_id}.wav"
                    supabase_admin.storage.from_("voice-recordings").upload(
                        storage_path,
                        audio_bytes,
                        {"content-type": "audio/wav", "upsert": "true"},
                    )
                    recording_storage_path = storage_path
            except SarvamAPIError as exc:
                logger.warning("Recording fetch failed for interaction_id=%s: %s", interaction_id, exc)
            except Exception as exc:
                logger.warning("Recording upload failed for interaction_id=%s: %s", interaction_id, exc)

        # Determine if this attempt is the newest retry_attempt for the logical call
        all_attempts = (
            supabase_admin.table("voiceagent_call_executions")
            .select("id, retry_attempt, is_latest_attempt")
            .eq("user_identifier", resolved_user_identifier)
            .execute()
            .data
            or []
        )
        max_existing_retry = max([int(a.get("retry_attempt") or 0) for a in all_attempts] + [0])
        is_newest = retry_attempt >= max_existing_retry

        if is_newest:
            # Clear is_latest_attempt on other rows before setting True on target
            for a in all_attempts:
                if a.get("is_latest_attempt") and str(a["id"]) != target_exec_id:
                    supabase_admin.table("voiceagent_call_executions").update(
                        {"is_latest_attempt": False}
                    ).eq("id", str(a["id"])).execute()

        update_fields: Dict[str, Any] = {
            "cohort_id": cohort_id or base_exec.get("cohort_id"),
            "attempt_id": attempt_id,
            "interaction_id": interaction_id,
            "connectivity_status": payload.get("connectivity_status"),
            "completion_status": str(payload.get("completion_status") or "completed").lower(),
            "next_action_status": payload.get("next_action_status"),
            "failure_reason": payload.get("failure_reason"),
            "duration_seconds": payload.get("duration"),
            "executed_at": payload.get("executed_at"),
            "start_datetime": payload.get("start_datetime"),
            "end_datetime": payload.get("end_datetime"),
            "interaction_transcript": payload.get("interaction_transcript"),
            "initial_agent_variables": payload.get("initial_agent_variables") or base_exec.get("initial_agent_variables"),
            "final_agent_variables": payload.get("final_agent_variables"),
            "output_agent_variables": payload.get("output_agent_variables"),
            "recording_storage_path": recording_storage_path,
            "webhook_event_id": event_id,
            "is_latest_attempt": is_newest,
        }

        if target_row or retry_attempt == 0:
            supabase_admin.table("voiceagent_call_executions").update(update_fields).eq(
                "id", target_exec_id
            ).execute()
        else:
            insert_retry_row = {
                "id": target_exec_id,
                "company_id": company_id,
                "outbound_campaign_id": base_exec.get("outbound_campaign_id"),
                "sarvam_campaign_id": base_exec.get("sarvam_campaign_id"),
                "batch_id": base_exec.get("batch_id"),
                "employee_user_id": base_exec.get("employee_user_id"),
                "department_id": base_exec.get("department_id"),
                "department_name_snapshot": base_exec.get("department_name_snapshot"),
                "initiated_by_user_id": base_exec.get("initiated_by_user_id"),
                "recipient_name": base_exec.get("recipient_name"),
                "recipient_phone": base_exec.get("recipient_phone"),
                "user_identifier": resolved_user_identifier,
                "call_mode": base_exec.get("call_mode") or "campaign_cohort",
                "retry_attempt": retry_attempt,
                "parent_execution_id": parent_id,
                **update_fields,
            }
            supabase_admin.table("voiceagent_call_executions").insert(insert_retry_row).execute()

        return {"matched": True, "company_id": company_id, "execution_id": target_exec_id}
