"""
Forward finished podcast/video sessions to Mixpanel (EU) over HTTP.

- One `content_session` event per session. A session is "finished" once it has been idle for
  IDLE_MINUTES (the client keeps flushing cumulative values until then), so Mixpanel sees final numbers.
- Only the project token is needed for /track; no API secret / service account.
- Only a UUID user id, company id, department ids/names and content ids are sent. No name or email.
- Failures never affect the learner: rows stay unsent and are retried on the next sweep.
"""
from __future__ import annotations

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import httpx

logger = logging.getLogger("lucid.mixpanel")

IDLE_MINUTES = 10
BATCH_SIZE = 50
IST = timezone(timedelta(hours=5, minutes=30))   # no DST


def _api_host() -> str:
    return (os.getenv("MIXPANEL_API_HOST") or "https://api-eu.mixpanel.com").rstrip("/")


def _token() -> Optional[str]:
    return (os.getenv("MIXPANEL_PROJECT_TOKEN") or "").strip() or None


def _parse_ts(value: Any) -> datetime:
    if isinstance(value, datetime):
        dt = value
    else:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def build_mixpanel_event(row: Dict[str, Any], token: str, dept: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Pure: map one session row to a Mixpanel /track event."""
    started = _parse_ts(row["started_at"]).astimezone(timezone.utc)
    ist = started.astimezone(IST)
    dept = dept or {}
    props = {
        "token": token,
        "distinct_id": str(row["user_id"]),
        "time": int(started.timestamp()),
        "$insert_id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"{row['user_id']}:{row['session_id']}")),  # <= 36 chars
        "company_id": row.get("company_id"),
        "processed_module_id": str(row["processed_module_id"]),
        "sprint_module_id": row.get("training_module_id"),
        "module_title": row.get("module_title"),
        "content_type": row["content_type"],
        "language": row.get("language"),
        "surface": row.get("surface"),
        "app_version": row.get("app_version"),
        "watched_seconds": row.get("watched_seconds", 0),
        "content_duration_seconds": row.get("content_duration_seconds", 0),
        "progress_pct": float(row.get("progress_pct") or 0),
        "completed": bool(row.get("completed")),
        "function": dept.get("function"),
        "sub_function": dept.get("sub_function"),
        "hour_ist": ist.hour,
        "dow_ist": ist.strftime("%A"),
        "event_schema_version": row.get("event_schema_version", 1),
    }
    return {"event": "content_session", "properties": {k: v for k, v in props.items() if v is not None}}


async def _post(events: List[Dict[str, Any]]) -> bool:
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{_api_host()}/track",
                params={"ip": 0, "verbose": 1},
                json=events,
                headers={"Content-Type": "application/json", "Accept": "text/plain"},
            )
        body = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        ok = resp.status_code == 200 and body.get("status") == 1
        if not ok:
            logger.warning("Mixpanel rejected batch: %s %s", resp.status_code, str(body)[:200])
        return ok
    except Exception as exc:
        logger.warning("Mixpanel send failed: %s", exc)
        return False


def _department_map(db, user_ids: List[str]) -> Dict[str, Dict[str, Any]]:
    """user_id -> {function, sub_function} names. Best effort; empty on any failure."""
    try:
        users = db.table("users").select("user_id, function_id, sub_function_id").in_("user_id", user_ids).execute().data or []
        fn_ids = sorted({u["function_id"] for u in users if u.get("function_id")})
        sf_ids = sorted({u["sub_function_id"] for u in users if u.get("sub_function_id")})
        fns = {}
        sfs = {}
        if fn_ids:
            fns = {r["function_id"]: r["function_name"] for r in
                   (db.table("function").select("function_id, function_name").in_("function_id", fn_ids).execute().data or [])}
        if sf_ids:
            sfs = {r["sub_function_id"]: r["sub_function_name"] for r in
                   (db.table("sub_function").select("sub_function_id, sub_function_name").in_("sub_function_id", sf_ids).execute().data or [])}
        return {u["user_id"]: {"function": fns.get(u.get("function_id")), "sub_function": sfs.get(u.get("sub_function_id"))} for u in users}
    except Exception as exc:
        logger.warning("department lookup failed: %s", exc)
        return {}


async def forward_idle_sessions(limit: int = 200) -> int:
    """Forward idle, unsent sessions to Mixpanel. Returns the number forwarded."""
    token = _token()
    if not token:
        return 0

    from utils.auth_bridge import get_service_supabase_client

    db = get_service_supabase_client()
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=IDLE_MINUTES)).isoformat()
    candidates = (
        db.table("content_consumption_events")
        .select("*")
        .is_("mixpanel_sent_at", "null")
        .lt("updated_at", cutoff)
        .order("updated_at")
        .limit(limit)
        .execute()
        .data
        or []
    )
    if not candidates:
        return 0

    # Atomically claim so several workers don't double send (Mixpanel also dedupes on $insert_id).
    now_iso = datetime.now(timezone.utc).isoformat()
    ids = [c["event_id"] for c in candidates]
    claimed = (
        db.table("content_consumption_events")
        .update({"mixpanel_sent_at": now_iso})
        .in_("event_id", ids)
        .is_("mixpanel_sent_at", "null")
        .execute()
        .data
        or []
    )
    if not claimed:
        return 0

    depts = _department_map(db, sorted({str(r["user_id"]) for r in claimed}))
    sent = 0
    for i in range(0, len(claimed), BATCH_SIZE):
        chunk = claimed[i : i + BATCH_SIZE]
        payload = [build_mixpanel_event(r, token, depts.get(str(r["user_id"]))) for r in chunk]
        if await _post(payload):
            sent += len(chunk)
        else:  # release the claim so the next sweep retries
            db.table("content_consumption_events").update({"mixpanel_sent_at": None}).in_(
                "event_id", [r["event_id"] for r in chunk]
            ).execute()
    return sent


def build_quiz_submit_event(
    token: str,
    user_id: str,
    processed_module_id: str,
    score: int,
    max_score: int,
    pass_status: Optional[bool],
    assessment_type: Optional[str] = None,
    company_id: Optional[str] = None,
    module_title: Optional[str] = None,
    dept: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Pure: one `quiz_submit` event (every submit/retake is its own event)."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ist = now.astimezone(IST)
    dept = dept or {}
    pct = round(score * 100.0 / max_score, 1) if max_score else 0.0
    props = {
        "token": token,
        "distinct_id": str(user_id),
        "time": int(now.timestamp()),
        "$insert_id": str(uuid.uuid4()),
        "company_id": company_id,
        "processed_module_id": str(processed_module_id),
        "module_title": module_title,
        "assessment_type": assessment_type,
        "score": score,
        "max_score": max_score,
        "score_pct": pct,
        "pass": pass_status,            # authoritative module_progress.pass_status; omitted if no threshold
        "function": dept.get("function"),
        "sub_function": dept.get("sub_function"),
        "hour_ist": ist.hour,
        "dow_ist": ist.strftime("%A"),
        "event_schema_version": 1,
    }
    return {"event": "quiz_submit", "properties": {k: v for k, v in props.items() if v is not None}}


async def track_quiz_submit(
    user_id: str,
    processed_module_id: str,
    score: int,
    max_score: int,
    pass_status: Optional[bool],
    assessment_type: Optional[str] = None,
    company_id: Optional[str] = None,
) -> bool:
    """Fire-and-forget quiz outcome for format -> outcome analysis. Never raises; no-op without a token."""
    try:
        token = _token()
        if not token:
            return False
        from utils.auth_bridge import get_service_supabase_client

        db = get_service_supabase_client()
        title = None
        try:
            r = (
                db.table("processed_modules").select("title")
                .eq("processed_module_id", processed_module_id).maybe_single().execute()
            )
            title = (getattr(r, "data", None) or {}).get("title")
        except Exception:
            pass
        dept = _department_map(db, [str(user_id)]).get(str(user_id))
        event = build_quiz_submit_event(
            token, user_id, processed_module_id, score, max_score, pass_status,
            assessment_type, company_id, title, dept,
        )
        return await _post([event])
    except Exception as exc:
        logger.warning("quiz_submit tracking failed: %s", exc)
        return False
