"""
Podcast / explainer-video session ingestion.

Pure helpers (normalisation, capping, merging) are kept free of I/O so they can be unit tested;
`ingest_sessions` does the database work.
"""
from __future__ import annotations

import logging
import math
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger("lucid.content_events")

COMPLETION_THRESHOLD = 0.9      # >= 90% of the content actually played counts as completed
END_REQUIRES_WATCHED_RATIO = 0.5  # "reached end" only counts after at least this share was really played
MAX_SESSION_AGE_DAYS = 7        # a session that started longer ago than this (after skew correction) is re-stamped to now
CLOCK_SKEW_TOLERANCE_SECONDS = 60
ELAPSED_RATE_ALLOWANCE = 4.0    # watched time can't exceed real elapsed time x this (+ slack): playback speed <= ~3x
ELAPSED_SLACK_SECONDS = 120
MAX_WATCH_RATIO = 1.5           # watched time may not exceed 1.5x content length (replays/pauses)
MAX_SECONDS = 86400
KNOWN_LANGUAGES = {
    "en", "hinglish", "hindi", "bengali", "kannada", "tamil", "telugu", "marathi",
    "german", "spanish", "french", "italian", "russian", "polish", "ukrainian", "romanian",
    "dutch", "punjabi", "gujarati", "urdu", "odia",
}
_LANG_RE = re.compile(r"[^a-z0-9_\-]")


def normalize_language(raw: Optional[str]) -> Tuple[str, Optional[str]]:
    """Return (language, raw_if_unknown). Unknown values are stored as 'other' + raw in metadata."""
    value = _LANG_RE.sub("", (raw or "en").strip().lower())[:32] or "en"
    if value in ("english", "en-us", "en-gb", "en_in", "en-in"):
        value = "en"
    if value in KNOWN_LANGUAGES:
        return value, None
    return "other", value


def _clamp_int(value: Any, upper: int = MAX_SECONDS) -> int:
    try:
        number = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(number, upper))


def clock_skew_seconds(client_sent_at: Optional[datetime], now: Optional[datetime] = None) -> float:
    """Server time minus device time at the moment of the request (0 when unknown or within tolerance)."""
    if not isinstance(client_sent_at, datetime):
        return 0.0
    now = now or datetime.now(timezone.utc)
    if client_sent_at.tzinfo is None:
        client_sent_at = client_sent_at.replace(tzinfo=timezone.utc)
    skew = (now - client_sent_at).total_seconds()
    return skew if abs(skew) > CLOCK_SKEW_TOLERANCE_SECONDS else 0.0


def _parse_dt(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _resolve_started_at(
    event: Dict[str, Any],
    existing: Optional[Dict[str, Any]],
    now: datetime,
    skew_seconds: float,
) -> Tuple[Optional[datetime], bool]:
    """
    Returns (started_at, trusted). `trusted` is False when the client value was missing/implausible and
    the receive time was substituted, in which case elapsed-time sanity checks must not be applied.
    """
    if existing and existing.get("started_at"):          # first start wins
        raw = existing["started_at"]
        try:
            dt = raw if isinstance(raw, datetime) else datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
            return (dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)), True
        except ValueError:
            return now, False
    started = event.get("started_at")
    if not isinstance(started, datetime):
        return now, False
    if started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    # Device clocks drift: shift by the skew measured on this request (server now - client now).
    if skew_seconds:
        started = started + timedelta(seconds=skew_seconds)
    if started > now + timedelta(seconds=CLOCK_SKEW_TOLERANCE_SECONDS) or (now - started).days > MAX_SESSION_AGE_DAYS:
        return now, False                                  # implausible: use the receive time
    if started > now:
        return now, False
    return started, True


def build_session_row(
    event: Dict[str, Any],
    existing: Optional[Dict[str, Any]] = None,
    now: Optional[datetime] = None,
    skew_seconds: float = 0.0,
) -> Dict[str, Any]:
    """
    Turn one client session summary into a DB row (without identity fields).

    Client values are cumulative for the session. Against an existing row we keep the larger of
    each value, so a late or out-of-order flush can never shrink a session.
    """
    now = now or datetime.now(timezone.utc)
    duration = _clamp_int(event.get("content_duration_seconds"))
    raw_watched = _clamp_int(event.get("watched_seconds"))
    watched = raw_watched
    metadata: Dict[str, Any] = {}

    started_dt, started_trusted = _resolve_started_at(event, existing, now, skew_seconds)

    if duration > 0:
        cap = int(math.ceil(duration * MAX_WATCH_RATIO))
        if watched > cap:
            metadata["raw_watched_seconds"] = raw_watched
            metadata["watched_capped"] = True
            watched = cap

    # A learner cannot have watched more than the real time that has passed. Three cases, never fail-open:
    #  - existing row: growth since the last flush is bounded by SERVER elapsed time (updated_at is ours);
    #  - first flush with a believable start time: bounded by elapsed time since that start;
    #  - first flush with a missing/implausible start: conservative cap, flagged as unverified.
    if existing:
        last_seen = _parse_dt(existing.get("updated_at"))
        if last_seen is not None:
            gap = max(0.0, (now - last_seen).total_seconds())
            growth_cap = int(existing.get("watched_seconds") or 0) + int(math.ceil(gap * ELAPSED_RATE_ALLOWANCE)) + ELAPSED_SLACK_SECONDS
            if watched > growth_cap:
                metadata.setdefault("raw_watched_seconds", raw_watched)
                metadata["watched_elapsed_capped"] = True
                watched = growth_cap
    if started_trusted and started_dt is not None:
        elapsed_cap = int(math.ceil(max(0.0, (now - started_dt).total_seconds()) * ELAPSED_RATE_ALLOWANCE)) + ELAPSED_SLACK_SECONDS
        if watched > elapsed_cap:
            metadata.setdefault("raw_watched_seconds", raw_watched)
            metadata["watched_elapsed_capped"] = True
            watched = elapsed_cap
    elif not existing:
        metadata["start_unverified"] = True
        if watched > ELAPSED_SLACK_SECONDS:
            metadata.setdefault("raw_watched_seconds", raw_watched)
            metadata["watched_elapsed_capped"] = True
            watched = ELAPSED_SLACK_SECONDS

    max_position = _clamp_int(event.get("max_position_seconds"))
    if duration > 0:
        max_position = min(max_position, duration)

    if existing:
        watched = max(watched, int(existing.get("watched_seconds") or 0))
        max_position = max(max_position, int(existing.get("max_position_seconds") or 0))
        duration = max(duration, int(existing.get("content_duration_seconds") or 0))

    # The end only counts when the learner really played a good part of the content (the apps enforce
    # this too; the server must not rely on it).
    reached_end = bool(event.get("reached_end")) and duration > 0 and watched >= duration * END_REQUIRES_WATCHED_RATIO
    completed = reached_end or (duration > 0 and watched >= duration * COMPLETION_THRESHOLD)
    if existing and existing.get("completed"):
        completed = True

    progress_pct = 0.0
    if duration > 0:
        progress_pct = round(min(100.0, max_position * 100.0 / duration), 2)
    if reached_end:
        progress_pct = 100.0
    if existing:                                   # a later flush can never lower the furthest point
        try:
            progress_pct = max(progress_pct, float(existing.get("progress_pct") or 0))
        except (TypeError, ValueError):
            pass

    language, raw_language = normalize_language(event.get("language"))
    if raw_language:
        metadata["raw_language"] = raw_language

    row_started_at = started_dt.isoformat() if started_dt else now.isoformat()

    row = {
        "session_id": event["session_id"],
        "processed_module_id": str(event["processed_module_id"]),
        "content_type": event["content_type"],
        "language": language,
        "surface": event["surface"],
        "app_version": (event.get("app_version") or None),
        "watched_seconds": watched,
        "content_duration_seconds": duration,
        "max_position_seconds": max_position,
        "progress_pct": progress_pct,
        "completed": completed,
        "started_at": row_started_at,
        "updated_at": now.isoformat(),
        "metadata": metadata,
    }
    return row


async def ingest_sessions(
    user_id: str,
    company_id: Optional[str],
    events: List[Dict[str, Any]],
    client_sent_at: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Validate against the DB, upsert sessions, and keep module_progress.audio_listen_duration current."""
    from utils.auth_bridge import get_service_supabase_client

    db = get_service_supabase_client()

    # Tenant authorization never trusts request-derived context (e.g. an X-Company-ID header):
    # the company always comes from the users table for the authenticated user.
    u = db.table("users").select("company_id").eq("user_id", user_id).maybe_single().execute()
    company_id = (getattr(u, "data", None) or {}).get("company_id")

    if not company_id:  # fail closed: without a tenant we cannot authorize any module
        return {
            "accepted": 0,
            "rejected": [{"session_id": e["session_id"], "reason": "unknown_module"} for e in events],
        }

    module_ids = sorted({str(e["processed_module_id"]) for e in events})
    mods = (
        db.table("processed_modules")
        .select("processed_module_id, original_module_id, title")
        .in_("processed_module_id", module_ids)
        .execute()
    )
    mods_data = getattr(mods, "data", None) or []

    # Tenant scoping: only modules whose source training module belongs to the caller's company.
    orig_ids = sorted({m["original_module_id"] for m in mods_data if m.get("original_module_id")})
    allowed: set = set()
    if orig_ids:
        owned = (
            db.table("training_modules")
            .select("module_id")
            .in_("module_id", orig_ids)
            .eq("company_id", company_id)
            .execute()
        )
        allowed = {r["module_id"] for r in (getattr(owned, "data", None) or [])}
    module_map = {m["processed_module_id"]: m for m in mods_data if m.get("original_module_id") in allowed}

    session_ids = sorted({e["session_id"] for e in events})
    existing_resp = (
        db.table("content_consumption_events")
        .select("*")
        .eq("user_id", user_id)
        .in_("session_id", session_ids)
        .execute()
    )
    existing_map = {r["session_id"]: r for r in (getattr(existing_resp, "data", None) or [])}

    skew = clock_skew_seconds(client_sent_at)
    rows: List[Dict[str, Any]] = []
    rejected: List[Dict[str, str]] = []
    for ev in events:
        mod = module_map.get(str(ev["processed_module_id"]))
        if not mod:
            rejected.append({"session_id": ev["session_id"], "reason": "unknown_module"})
            continue
        row = build_session_row(ev, existing_map.get(ev["session_id"]), skew_seconds=skew)
        row.update(
            user_id=user_id,
            company_id=company_id,
            training_module_id=mod.get("original_module_id"),
            module_title=mod.get("title"),
        )
        rows.append(row)

    if rows:
        db.table("content_consumption_events").upsert(rows, on_conflict="user_id,session_id").execute()

    podcast_modules = sorted({r["processed_module_id"] for r in rows if r["content_type"] == "podcast"})
    for pm_id in podcast_modules:
        try:
            await sync_audio_listen_duration(user_id, pm_id)
        except Exception as exc:  # never fail ingestion because of the progress cache
            logger.warning("audio_listen_duration sync failed for %s/%s: %s", user_id, pm_id, exc)

    return {"accepted": len(rows), "rejected": rejected}


async def sync_audio_listen_duration(user_id: str, processed_module_id: str) -> None:
    """
    Keep module_progress.audio_listen_duration = total seconds actually listened (all podcast sessions).

    Mirrors web: the progress row is created on first play via the view-only path (sets started_at only,
    never completion or scores). An existing row is only updated for this single column.
    """
    from utils.auth_bridge import get_service_supabase_client
    from utils.db.module_progress_db import create_or_update_progress
    from utils.redis_client import invalidate_dashboard_cache

    db = get_service_supabase_client()

    sessions = (
        db.table("content_consumption_events")
        .select("watched_seconds")
        .eq("user_id", user_id)
        .eq("processed_module_id", processed_module_id)
        .eq("content_type", "podcast")
        .execute()
    )
    total = sum(int(r.get("watched_seconds") or 0) for r in (getattr(sessions, "data", None) or []))

    # Seconds from sessions already purged by the retention job (never let a purge lower the total).
    try:
        base = (
            db.table("content_listen_baseline")
            .select("podcast_seconds")
            .eq("user_id", user_id)
            .eq("processed_module_id", processed_module_id)
            .maybe_single()
            .execute()
        )
        total += int((getattr(base, "data", None) or {}).get("podcast_seconds") or 0)
    except Exception as exc:                     # table not created yet / lookup failed: baseline is 0
        logger.debug("listen baseline unavailable for %s/%s: %s", user_id, processed_module_id, exc)

    existing = (
        db.table("module_progress")
        .select("module_progress_id, audio_listen_duration")
        .eq("user_id", user_id)
        .eq("processed_module_id", processed_module_id)
        .maybe_single()
        .execute()
    )
    existing_row = getattr(existing, "data", None)

    if not existing_row:
        await create_or_update_progress(
            user_id,
            {"user_id": user_id, "processed_module_id": processed_module_id, "viewOnly": True},
        )

    if not existing_row or int(existing_row.get("audio_listen_duration") or 0) != total:
        (
            db.table("module_progress")
            .update({"audio_listen_duration": total})
            .eq("user_id", user_id)
            .eq("processed_module_id", processed_module_id)
            .execute()
        )
        invalidate_dashboard_cache(user_id)


# ---- abuse protection ---------------------------------------------------------------------------
INGEST_REQUESTS_PER_MINUTE = 120
INGEST_SNAPSHOTS_PER_DAY = 6000      # cumulative snapshots re-sent every 30 s count each time (~3x a heavy day)


def enforce_ingest_limits(user_id: str, n_events: int) -> None:
    """Raise HTTP 429 when a user floods the endpoint. Fails open if Redis is unavailable."""
    from fastapi import HTTPException

    try:
        from utils.redis_client import redis_client

        minute_key = f"ratelimit:{user_id}:content-events:min"
        per_min = redis_client.incr(minute_key)
        if per_min == 1:
            redis_client.expire(minute_key, 60)

        day_key = f"ratelimit:{user_id}:content-events:day"
        per_day = redis_client.incrby(day_key, max(1, int(n_events)))
        if redis_client.ttl(day_key) in (-1, None):
            redis_client.expire(day_key, 86400)
    except Exception:
        return

    if per_min > INGEST_REQUESTS_PER_MINUTE:
        raise HTTPException(status_code=429, detail="Too many requests", headers={"Retry-After": "60"})
    if per_day > INGEST_SNAPSHOTS_PER_DAY:
        raise HTTPException(status_code=429, detail="Daily limit reached", headers={"Retry-After": "3600"})
