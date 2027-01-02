from __future__ import annotations

import asyncio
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
from .sanitizer import sanitize_webhook_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_survey_service import normalize_phone_e164

logger = logging.getLogger(__name__)

_MAX_WEBHOOK_AGE_SECONDS = 300
_DEFAULT_MAX_RETRIES = 5

_VALID_COMPLETION_STATUSES = frozenset({"completed", "partial", "failed"})
_VALID_CONNECTIVITY_STATUSES = frozenset({"connected", "busy", "no_answer", "failed"})
_VALID_NEXT_ACTION_STATUSES = frozenset(
    {
        "retry",
        "reschedule",
        "business_retry",
        "short_duration_retry",
        "provider_error_retry",
        "internal_error_retry",
    }
)


def verify_sarvam_signature(
    *,
    raw_body: bytes,
    signature_header: Optional[str],
    timestamp_header: Optional[str],
    signing_secret: str,
    max_age_seconds: int = _MAX_WEBHOOK_AGE_SECONDS,
) -> Tuple[bool, Optional[datetime], Optional[str]]:
    """Verify Sarvam-Signature (sha256=<hex>) and Sarvam-Timestamp over timestamp + '.' + raw_body."""
    if not signing_secret or not timestamp_header or not signature_header:
        return False, None, "Missing signing secret, Sarvam-Signature, or Sarvam-Timestamp header"

    ts_str = str(timestamp_header).strip()
    try:
        ts_int = int(ts_str)
    except (TypeError, ValueError):
        return False, None, "Invalid Sarvam-Timestamp header"

    now_ts = int(time.time())
    if abs(now_ts - ts_int) > max_age_seconds:
        return False, None, "Sarvam-Timestamp expired or outside 5-minute replay window"

    delivery_dt = datetime.fromtimestamp(ts_int, tz=timezone.utc)
    presented_sig = str(signature_header).strip()
    expected_digest = hmac.new(
        signing_secret.strip().encode("utf-8"),
        ts_str.encode("utf-8") + b"." + raw_body,
        hashlib.sha256,
    ).hexdigest()
    expected_signature = f"sha256={expected_digest}"

    if hmac.compare_digest(expected_signature, presented_sig):
        return True, delivery_dt, None

    logger.warning(
        "Sarvam signature mismatch: header=%s received_prefix=%s computed_prefix=%s body_bytes=%d",
        "Sarvam-Signature",
        presented_sig[:12],
        expected_signature[:12],
        len(raw_body),
    )
    return False, delivery_dt, "Invalid Sarvam-Signature"


def _extract_bearer_token(auth_header: Optional[str]) -> Optional[str]:
    if not auth_header:
        return None
    parts = str(auth_header).strip().split(None, 1)
    if len(parts) == 2 and parts[0].lower() == "bearer":
        return parts[1].strip()
    return None


def classify_and_validate_payload(payload: Dict[str, Any]) -> Tuple[str, Optional[str]]:
    """Classify Sarvam webhook payload into outbound_attempt, inbound_call, or unknown."""
    campaign_id = str(payload.get("campaign_id") or "").strip()
    attempt_id = str(payload.get("attempt_id") or "").strip()
    deployment_id = str(payload.get("deployment_id") or "").strip()
    interaction_id = str(payload.get("interaction_id") or payload.get("id") or "").strip()

    if campaign_id:
        if not attempt_id:
            return "unknown", "missing_attempt_id"
        comp_status = payload.get("completion_status")
        if comp_status is not None and str(comp_status).strip().lower() not in _VALID_COMPLETION_STATUSES:
            return "unknown", "invalid_completion_status"
        conn_status = payload.get("connectivity_status")
        if conn_status is not None and str(conn_status).strip().lower() not in _VALID_CONNECTIVITY_STATUSES:
            return "unknown", "invalid_connectivity_status"
        next_status = payload.get("next_action_status")
        if next_status is not None and str(next_status).strip().lower() not in _VALID_NEXT_ACTION_STATUSES:
            return "unknown", "invalid_next_action_status"
        return "outbound_attempt", None

    if deployment_id:
        if not interaction_id:
            return "unknown", "missing_interaction_id"
        return "inbound_call", None

    return "unknown", "unrecognized_payload_type"


class VoiceWebhookService:
    """Handles signed Sarvam webhook ingestion, deduplication, and async execution persistence."""

    def __init__(self, sarvam_service: Optional[SarvamService] = None) -> None:
        self.sarvam = sarvam_service or SarvamService()

    def authenticate_webhook_request(
        self,
        *,
        raw_body: bytes,
        headers: Dict[str, str],
    ) -> Tuple[bool, Optional[datetime]]:
        """Authenticate incoming Sarvam webhook using configured auth mode (fail-closed)."""
        lower_headers = {k.lower(): v for k, v in headers.items() if v is not None}
        auth_mode = os.getenv("SARVAM_WEBHOOK_AUTH_MODE", "signed").strip().lower() or "signed"
        signing_secret = os.getenv("SARVAM_WEBHOOK_SIGNING_SECRET", "").strip()
        auth_token = os.getenv("SARVAM_WEBHOOK_AUTH_TOKEN", "").strip()
        legacy_token = os.getenv("SARVAM_WEBHOOK_TOKEN", "").strip()

        if auth_mode == "legacy_bearer":
            expected_token = auth_token or legacy_token
            if not expected_token:
                raise HTTPException(
                    status_code=503,
                    detail="Webhook bearer authentication is not configured.",
                )
            presented = _extract_bearer_token(lower_headers.get("authorization")) or str(
                lower_headers.get("x-webhook-token") or ""
            ).strip()
            if not presented or not hmac.compare_digest(presented, expected_token):
                logger.warning("Voice webhook bearer authentication failed (legacy_bearer mode)")
                raise HTTPException(status_code=401, detail="Invalid webhook bearer token")
            return False, None

        if not signing_secret:
            logger.error("SARVAM_WEBHOOK_SIGNING_SECRET is missing in signed webhook mode")
            raise HTTPException(
                status_code=503,
                detail="Webhook signing secret is not configured.",
            )

        ok, delivery_dt, err_msg = verify_sarvam_signature(
            raw_body=raw_body,
            signature_header=lower_headers.get("sarvam-signature"),
            timestamp_header=lower_headers.get("sarvam-timestamp"),
            signing_secret=signing_secret,
        )
        if not ok:
            logger.warning("Voice webhook signature verification failed: %s", err_msg)
            raise HTTPException(status_code=401, detail=err_msg or "Invalid webhook signature")

        if auth_token:
            presented_bearer = _extract_bearer_token(lower_headers.get("authorization"))
            if not presented_bearer or not hmac.compare_digest(presented_bearer, auth_token):
                logger.warning("Voice webhook bearer token check failed after valid HMAC")
                raise HTTPException(status_code=401, detail="Invalid webhook authorization header")

        return True, delivery_dt

    def ingest_sarvam_webhook(
        self,
        *,
        raw_body: bytes,
        headers: Dict[str, str],
    ) -> Tuple[Dict[str, Any], Optional[str]]:
        """Verify auth + signature, classify, sanitize PII, persist idempotently, return (response, event_id)."""
        lower_headers = {k.lower(): v for k, v in headers.items() if v is not None}
        signature_verified, delivery_dt = self.authenticate_webhook_request(
            raw_body=raw_body,
            headers=lower_headers,
        )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Payload must be a JSON object")
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Malformed webhook JSON payload") from exc

        event_type, quarantine_reason = classify_and_validate_payload(payload)
        sarvam_campaign_id = str(payload.get("campaign_id") or "").strip() or None
        cohort_id = str(payload.get("cohort_id") or "").strip() or None
        attempt_id = str(payload.get("attempt_id") or "").strip() or None
        interaction_id = str(payload.get("interaction_id") or payload.get("id") or "").strip() or None

        provider_event_id = (
            str(lower_headers.get("sarvam-delivery-id") or lower_headers.get("x-sarvam-delivery-id") or "").strip()
            or None
        )
        if event_type == "outbound_attempt" and attempt_id:
            idempotency_key = f"sarvam:outbound_attempt:{attempt_id}"
        elif event_type == "inbound_call" and interaction_id:
            idempotency_key = f"sarvam:inbound_call:{interaction_id}"
        else:
            body_digest = hashlib.sha256(raw_body).hexdigest()[:16]
            idempotency_key = f"sarvam:{event_type}:{attempt_id or interaction_id or 'na'}:{body_digest}"

        sanitized_payload = sanitize_webhook_payload(payload)
        initial_status = "quarantined" if event_type == "unknown" else "pending"
        resolved_company_id: Optional[str] = None
        deployment_id = str(payload.get("deployment_id") or "").strip() or None
        app_id = str(payload.get("app_id") or "").strip() or None

        # Correlation-only lookup (user_identifier is never persisted raw in webhook payload)
        raw_user_identifier = str(payload.get("user_identifier") or "").strip() or None
        if raw_user_identifier and event_type == "outbound_attempt":
            try:
                q = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select("id, company_id, sarvam_campaign_id")
                    .eq("user_identifier", raw_user_identifier)
                    .eq("retry_attempt", 0)
                    .limit(1)
                )
                corr_res = q.execute()
                corr_rows = corr_res.data if corr_res and isinstance(corr_res.data, list) else []
                if corr_rows:
                    corr_row = corr_rows[0]
                    row_camp = str(corr_row.get("sarvam_campaign_id") or "").strip()
                    if sarvam_campaign_id and row_camp and row_camp != sarvam_campaign_id:
                        initial_status = "quarantined"
                        quarantine_reason = "tenant_campaign_mismatch"
                    else:
                        resolved_company_id = str(corr_row.get("company_id") or "").strip() or None
                        if isinstance(sanitized_payload, dict):
                            sanitized_payload["_correlated_execution_id"] = str(corr_row["id"])
                elif not attempt_id:
                    initial_status = "quarantined"
                    quarantine_reason = "unresolved_user_identifier"
            except Exception:
                logger.warning("Correlation lookup failed for outbound_attempt")

        if event_type == "inbound_call" and not resolved_company_id:
            try:
                if deployment_id:
                    dep_res = (
                        supabase_admin.table("voice_agent_deployments")
                        .select("company_id")
                        .eq("sarvam_deployment_id", deployment_id)
                        .limit(1)
                        .execute()
                    )
                    if dep_res and isinstance(dep_res.data, list) and dep_res.data:
                        resolved_company_id = str(dep_res.data[0].get("company_id") or "").strip() or None
                if not resolved_company_id and app_id:
                    ag_res = (
                        supabase_admin.table("outbound_agents")
                        .select("company_id")
                        .eq("external_agent_id", app_id)
                        .limit(1)
                        .execute()
                    )
                    if ag_res and isinstance(ag_res.data, list) and ag_res.data:
                        resolved_company_id = str(ag_res.data[0].get("company_id") or "").strip() or None
            except Exception:
                logger.warning("Tenant lookup failed for inbound_call")

        insert_row: Dict[str, Any] = {
            "provider": "sarvam",
            "event_type": event_type,
            "provider_event_id": provider_event_id,
            "idempotency_key": idempotency_key,
            "sarvam_campaign_id": sarvam_campaign_id,
            "cohort_id": cohort_id,
            "attempt_id": attempt_id,
            "interaction_id": interaction_id,
            "company_id": resolved_company_id,
            "signature_verified": signature_verified,
            "delivery_timestamp": delivery_dt.isoformat() if delivery_dt else None,
            "processing_status": initial_status,
            "retry_count": 0,
            "payload": sanitized_payload,
            "error_message": quarantine_reason,
        }

        try:
            res = supabase_admin.table("voiceagent_webhook_events").insert(insert_row).execute()
            created = (res.data or [{}])[0]
            event_id = str(created.get("id") or "")
            if initial_status == "quarantined":
                logger.warning(
                    "Quarantined Sarvam webhook event_id=%s reason=%s",
                    event_id,
                    quarantine_reason,
                )
                return {"accepted": True, "event_id": event_id, "quarantined": True, "duplicate": False}, None
            return {"accepted": True, "event_id": event_id, "duplicate": False}, event_id or None
        except Exception as exc:
            msg = str(exc).lower()
            if "23505" in msg or "duplicate key" in msg or "unique constraint" in msg:
                existing_resp = (
                    supabase_admin.table("voiceagent_webhook_events")
                    .select("id, processing_status, retry_count")
                    .eq("provider", "sarvam")
                    .eq("idempotency_key", idempotency_key)
                    .maybe_single()
                    .execute()
                )
                existing = existing_resp.data if existing_resp else None
                if existing:
                    ex_id = str(existing.get("id") or "")
                    ex_status = str(existing.get("processing_status") or "")
                    ex_retries = int(existing.get("retry_count") or 0)
                    max_retries = int(os.getenv("SARVAM_WEBHOOK_MAX_RETRIES", str(_DEFAULT_MAX_RETRIES)))
                    if ex_status in ("failed", "processing_failed") and ex_retries < max_retries:
                        supabase_admin.table("voiceagent_webhook_events").update(
                            {
                                "processing_status": "pending",
                                "delivery_timestamp": delivery_dt.isoformat() if delivery_dt else None,
                                "payload": sanitized_payload,
                                "error_message": None,
                            }
                        ).eq("id", ex_id).in_("processing_status", ["failed", "processing_failed"]).execute()
                        return {"accepted": True, "event_id": ex_id, "duplicate": False, "recovered": True}, ex_id
                return {"accepted": True, "duplicate": True}, None
            logger.exception("Failed to persist voiceagent_webhook_events")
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

        if ev.get("processing_status") in ("processed", "quarantined"):
            return {"ok": True, "already_processed": True, "status": ev.get("processing_status")}

        retry_count = int(ev.get("retry_count") or 0)
        max_retries = int(os.getenv("SARVAM_WEBHOOK_MAX_RETRIES", str(_DEFAULT_MAX_RETRIES)))
        if retry_count >= max_retries:
            supabase_admin.table("voiceagent_webhook_events").update(
                {
                    "processing_status": "quarantined",
                    "error_message": "max_retries_exceeded",
                }
            ).eq("id", event_id).execute()
            return {"ok": False, "status": "quarantined", "reason": "max_retries_exceeded"}

        # Atomic claim guard: transition pending/unmatched -> processing, or reclaim stale processing (>300s)
        claimable_statuses = ["pending", "unmatched"]
        if ev.get("processing_status") == "processing":
            claimed_raw = ev.get("claimed_at")
            is_stale = False
            if claimed_raw:
                try:
                    claimed_dt = datetime.fromisoformat(str(claimed_raw).replace("Z", "+00:00"))
                    is_stale = (datetime.now(timezone.utc) - claimed_dt).total_seconds() > 300
                except ValueError:
                    is_stale = True
            if is_stale:
                claimable_statuses = ["processing"]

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
            .in_("processing_status", claimable_statuses)
            .execute()
        )
        if not (claim_resp.data or []):
            return {"ok": True, "skipped": "already_claimed_or_processed"}

        payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
        event_type = str(ev.get("event_type") or "unknown")

        try:
            result = await self._apply_payload_to_execution(
                event_id=event_id,
                event_type=event_type,
                payload=payload,
                attempt_id_hint=ev.get("attempt_id"),
                interaction_id_hint=ev.get("interaction_id"),
                cohort_id_hint=ev.get("cohort_id"),
            )
            if not result.get("matched"):
                if event_type == "inbound_call":
                    supabase_admin.table("voiceagent_webhook_events").update(
                        {
                            "processing_status": "processed",
                            "company_id": result.get("company_id"),
                            "processed_at": datetime.now(timezone.utc).isoformat(),
                            "error_message": None,
                            "payload": None,
                        }
                    ).eq("id", event_id).execute()
                    return {"ok": True, "status": "processed", "event_type": "inbound_call"}

                supabase_admin.table("voiceagent_webhook_events").update(
                    {
                        "processing_status": "unmatched",
                        "retry_count": retry_count + 1,
                        "error_message": "No matching voiceagent_call_executions record found",
                    }
                ).eq("id", event_id).execute()
                return {"ok": False, "status": "unmatched"}

            # Mark processed and scrub payload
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
            logger.exception("Error processing webhook event_id=%s", event_id)
            next_retries = retry_count + 1
            next_status = "quarantined" if next_retries >= max_retries else "failed"
            supabase_admin.table("voiceagent_webhook_events").update(
                {
                    "processing_status": next_status,
                    "retry_count": next_retries,
                    "error_message": type(exc).__name__,
                }
            ).eq("id", event_id).execute()
            return {"ok": False, "status": next_status, "error": type(exc).__name__}

    async def _apply_payload_to_execution(
        self,
        *,
        event_id: str,
        event_type: str = "outbound_attempt",
        payload: Dict[str, Any],
        attempt_id_hint: Optional[str] = None,
        interaction_id_hint: Optional[str] = None,
        cohort_id_hint: Optional[str] = None,
    ) -> Dict[str, Any]:
        raw_ident = str(payload.get("user_identifier") or "").strip() or None
        user_identifier = None if raw_ident in (None, "[REDACTED_PII]") else raw_ident
        attempt_id = str(attempt_id_hint or payload.get("attempt_id") or "").strip() or None
        interaction_id = str(interaction_id_hint or payload.get("interaction_id") or payload.get("id") or "").strip() or None
        cohort_id = str(cohort_id_hint or payload.get("cohort_id") or "").strip() or None
        raw_phone = str(payload.get("user_phone_number") or "").strip() or None
        norm_phone, _ = normalize_phone_e164(raw_phone) if raw_phone and "*" not in raw_phone else (None, None)
        retry_attempt = int(payload.get("retry_attempt") or 0)

        # 1. Resolve base execution record (prefer correlated internal UUID)
        base_exec: Optional[Dict[str, Any]] = None
        corr_exec_id = str(payload.get("_correlated_execution_id") or "").strip() or None
        if corr_exec_id:
            r = (
                supabase_admin.table("voiceagent_call_executions")
                .select("*")
                .eq("id", corr_exec_id)
                .limit(1)
                .execute()
            )
            if r.data:
                base_exec = r.data[0]

        if not base_exec and user_identifier:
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
            return {"matched": False, "company_id": None}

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

        resolved_recipient_name = str(base_exec.get("recipient_name") or "").strip() or None
        if not resolved_recipient_name:
            for var_key in ("final_agent_variables", "output_agent_variables", "initial_agent_variables"):
                vars_obj = payload.get(var_key) or base_exec.get(var_key)
                if isinstance(vars_obj, dict):
                    for name_key in ("user_name", "candidate_name", "full_name", "customer_name", "recipient_name", "name"):
                        if vars_obj.get(name_key):
                            resolved_recipient_name = str(vars_obj.get(name_key)).strip()
                            break
                if resolved_recipient_name:
                    break
        if not resolved_recipient_name and base_exec.get("employee_user_id"):
            try:
                u_res = (
                    supabase_admin.table("users")
                    .select("name")
                    .eq("user_id", str(base_exec["employee_user_id"]))
                    .limit(1)
                    .execute()
                )
                if u_res.data and u_res.data[0].get("name"):
                    resolved_recipient_name = str(u_res.data[0]["name"]).strip()
            except Exception:
                pass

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
        if resolved_recipient_name and not base_exec.get("recipient_name"):
            update_fields["recipient_name"] = resolved_recipient_name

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

        # Auto-evaluate completed calls in the background and alert on critical violations
        auto_eval_enabled = os.getenv("EVAL_AUTO_EVALUATE_WEBHOOK", "true").strip().lower() != "false"
        if auto_eval_enabled and interaction_id and payload.get("interaction_transcript"):
            async def _auto_eval_bg() -> None:
                try:
                    from evaluations.alerts import send_critical_guardrail_alert
                    from evaluations.services.evaluation_service import EvaluationService

                    eval_res = await EvaluationService().evaluate_interaction(
                        interaction_id=str(interaction_id),
                        app_id=str(app_id) if app_id else None,
                        company_id=company_id,
                    )
                    if eval_res:
                        await send_critical_guardrail_alert(eval_res)
                except Exception as eval_exc:
                    logger.warning(
                        "Background auto-evaluation failed for interaction_id=%s: %s",
                        interaction_id,
                        eval_exc,
                    )

            try:
                asyncio.create_task(_auto_eval_bg())
            except RuntimeError:
                pass

        return {"matched": True, "company_id": company_id, "execution_id": target_exec_id}
