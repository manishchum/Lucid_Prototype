"""
Developer "Content Insights": calls the aggregate SQL functions (insights_v2_*) and shapes the result
for the page (contract: insights_v2_contract.md).
Aggregates only: no learner names/emails ever leave this module.
"""
from __future__ import annotations

import logging
import os
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

logger = logging.getLogger("lucid.developer_insights")

ALLOWED_DAYS = (7, 30, 90)
MAX_RANGE_DAYS = 365
FORMAT_GROUPS = ("podcast_only", "video_only", "both", "neither")
CACHE_TTL_SECONDS = 60
RPC_PAGE = 1000                      # Supabase returns at most this many rows per request

DEFAULT_TIMEZONE = "Asia/Kolkata"
TIMEZONES: List[Dict[str, str]] = [
    {"id": "Asia/Kolkata", "label": "India (IST)"},
    {"id": "UTC", "label": "UTC"},
    {"id": "Europe/London", "label": "UK (London)"},
    {"id": "Europe/Berlin", "label": "Central Europe (Berlin)"},
    {"id": "Asia/Dubai", "label": "Gulf (Dubai)"},
    {"id": "Asia/Singapore", "label": "Singapore"},
    {"id": "America/New_York", "label": "US Eastern (New York)"},
    {"id": "America/Los_Angeles", "label": "US Pacific (Los Angeles)"},
    {"id": "Australia/Sydney", "label": "Australia (Sydney)"},
]
TIMEZONE_IDS = {t["id"] for t in TIMEZONES}


class WindowError(ValueError):
    """The requested date range is not valid (becomes HTTP 422)."""


def internal_domains() -> List[str]:
    """Email domains treated as internal staff (same list that gates the page)."""
    raw = os.getenv("INSIGHTS_ALLOWED_EMAIL_DOMAINS", "workfloww.ai")
    return sorted({d.strip().lower().lstrip("@") for d in raw.split(",") if d.strip()})


def _num(value: Any) -> Any:
    """JSON numbers only: PostgREST can hand back numerics as strings or Decimals."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value
    try:
        f = float(value)
        return int(f) if f.is_integer() and "." not in str(value) else f
    except (TypeError, ValueError):
        return None


# ---- date window ---------------------------------------------------------------------------------------

def resolve_window(
    days: int,
    date_from: Optional[date],
    date_to: Optional[date],
    tz: str,
    now: Optional[datetime] = None,
) -> Tuple[datetime, datetime, Dict[str, int], bool, int]:
    """
    Returns (from_utc, to_utc, weekday_counts, custom_range, span_days).

    Presets: the last N local calendar days including today (so a "30 days" view always starts at a
    local midnight). Custom: date_from..date_to inclusive in the chosen timezone. weekday_counts says how
    many of each ISO weekday (1=Mon..7=Sun) fall in the range, so the page can show "avg per day".
    """
    now = now or datetime.now(timezone.utc)
    zone = ZoneInfo(tz)
    today = now.astimezone(zone).date()

    if date_from is not None or date_to is not None:
        if date_from is None or date_to is None:
            raise WindowError("date_from and date_to must be given together")
        if date_to < date_from:
            raise WindowError("date_to must not be before date_from")
        span = (date_to - date_from).days + 1
        if span > MAX_RANGE_DAYS:
            raise WindowError(f"the range may not be longer than {MAX_RANGE_DAYS} days")
        if date_from > today:
            raise WindowError("the range starts in the future")
        first, last_day = date_from, min(date_to, today)
        p_from = datetime.combine(first, time.min, tzinfo=zone)
        p_to = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=zone)
        custom = True
    else:
        first, last_day = today - timedelta(days=days - 1), today
        p_from = datetime.combine(first, time.min, tzinfo=zone)
        p_to = now
        span, custom = days, False

    counts = {str(i): 0 for i in range(1, 8)}
    d = first
    while d <= last_day:
        counts[str(d.isoweekday())] += 1
        d += timedelta(days=1)
    return p_from.astimezone(timezone.utc), p_to.astimezone(timezone.utc), counts, custom, span


# ---- shaping (pure) ----------------------------------------------------------------------------------------

def _empty_group() -> Dict[str, Any]:
    return {"learners": 0, "quizzed": 0, "passed": 0, "pass_rate": None, "avg_score_pct": None}


_ZERO_SUMMARY = {"sessions": 0, "learners": 0, "total_seconds": 0, "avg_seconds": None,
                 "avg_progress_pct": None, "avg_watched_pct": None, "completion_pct": None}


def _format_stats(r: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "learners": _num(r.get("learners")) or 0,
        "sessions": _num(r.get("sessions")) or 0,
        "total_seconds": _num(r.get("total_seconds")) or 0,
        "avg_seconds": _num(r.get("avg_seconds")),
        "avg_seconds_per_learner": _num(r.get("avg_seconds_per_learner")),
        "avg_progress_pct": _num(r.get("avg_progress_pct")),     # furthest point reached (skips raise it)
        "avg_watched_pct": _num(r.get("avg_watched_pct")),       # time actually played (skips do not)
        "completion_pct": _num(r.get("completion_pct")),
        "completed_learners": _num(r.get("completed_learners")) or 0,
        "avg_content_seconds": _num(r.get("avg_content_seconds")),
        "reach_pct": _num(r.get("reach_pct")),
    }


def shape_content_response(
    consumption: List[Dict[str, Any]],
    peak: List[Dict[str, Any]],
    outcomes: List[Dict[str, Any]],
    summary: List[Dict[str, Any]],
    languages: Optional[List[Dict[str, Any]]] = None,
    unconsumed: Optional[List[Dict[str, Any]]] = None,
    daily: Optional[List[Dict[str, Any]]] = None,
    health: Optional[Dict[str, Any]] = None,
    weekday_counts: Optional[Dict[str, int]] = None,
) -> Dict[str, Any]:
    """Pure: raw SQL rows -> the JSON the page consumes. Empty inputs give valid zeroed structures."""
    modules: Dict[str, Dict[str, Any]] = {}
    for r in consumption or []:
        pm = str(r["processed_module_id"])
        m = modules.setdefault(pm, {
            "processed_module_id": pm,
            "module_title": r.get("module_title"),
            "openers": _num(r.get("openers")) or 0,
            "podcast": None,
            "video": None,
            "total_sessions": 0,
            "total_seconds": 0,
        })
        if r.get("content_type") in ("podcast", "video"):
            fmt = _format_stats(r)
            m[r["content_type"]] = fmt
            m["total_sessions"] += fmt["sessions"]
            m["total_seconds"] += fmt["total_seconds"]
    module_list = sorted(modules.values(), key=lambda m: (-m["total_sessions"], m["module_title"] or ""))

    out_by_mod: Dict[str, Dict[str, Any]] = {}
    for r in outcomes or []:
        pm = str(r["processed_module_id"])
        o = out_by_mod.setdefault(pm, {
            "processed_module_id": pm,
            "module_title": r.get("module_title"),
            "groups": {g: _empty_group() for g in FORMAT_GROUPS},
        })
        g = r.get("format_group")
        if g in o["groups"]:
            o["groups"][g] = {
                "learners": _num(r.get("learners")) or 0,
                "quizzed": _num(r.get("quizzed")) or 0,
                "passed": _num(r.get("passed")) or 0,
                "pass_rate": _num(r.get("pass_rate")),
                "avg_score_pct": _num(r.get("avg_score_pct")),
            }
    outcome_list = sorted(out_by_mod.values(), key=lambda o: o["module_title"] or "")

    summary_by_type: Dict[str, Optional[Dict[str, Any]]] = {"podcast": None, "video": None, "all": None}
    for r in summary or []:
        if r.get("content_type") in summary_by_type:
            summary_by_type[r["content_type"]] = {
                "sessions": _num(r.get("sessions")) or 0,
                "learners": _num(r.get("learners")) or 0,
                "total_seconds": _num(r.get("total_seconds")) or 0,
                "avg_seconds": _num(r.get("avg_seconds")),
                "avg_progress_pct": _num(r.get("avg_progress_pct")),
                "avg_watched_pct": _num(r.get("avg_watched_pct")),
                "completion_pct": _num(r.get("completion_pct")),
            }
    for k in summary_by_type:
        summary_by_type[k] = summary_by_type[k] or dict(_ZERO_SUMMARY)

    peak_list = [
        {"dow": r["dow"], "hour": r["hour"], "content_type": r["content_type"],
         "sessions": _num(r.get("sessions")) or 0, "learners": _num(r.get("learners")) or 0,
         "watched_seconds": _num(r.get("watched_seconds")) or 0}
        for r in (peak or [])
    ]

    language_list = [
        {"language": r.get("language"), "content_type": r.get("content_type"),
         "learners": _num(r.get("learners")) or 0, "sessions": _num(r.get("sessions")) or 0,
         "total_seconds": _num(r.get("total_seconds")) or 0, "avg_watched_pct": _num(r.get("avg_watched_pct"))}
        for r in (languages or []) if r.get("content_type") in ("podcast", "video")
    ]
    unconsumed_list = [
        {"processed_module_id": str(r["processed_module_id"]), "module_title": r.get("module_title"),
         "has_podcast": bool(r.get("has_podcast")), "has_video": bool(r.get("has_video")),
         "openers": _num(r.get("openers")) or 0}
        for r in (unconsumed or [])
    ]
    daily_list = [
        {"day": r.get("day"), "content_type": r.get("content_type"),
         "sessions": _num(r.get("sessions")) or 0, "learners": _num(r.get("learners")) or 0,
         "total_seconds": _num(r.get("total_seconds")) or 0}
        for r in (daily or []) if r.get("content_type") in ("podcast", "video")
    ]
    health = health if isinstance(health, dict) else {}
    health_out = {
        "last_received_at": health.get("last_received_at"),
        "per_day": health.get("per_day") or [],
        "by_surface": health.get("by_surface") or [],
        "by_app_version": health.get("by_app_version") or [],
    }

    return {
        "summary": summary_by_type,
        "modules": module_list,
        "peak_times": peak_list,
        "weekday_counts": weekday_counts or {str(i): 0 for i in range(1, 8)},
        "outcomes": outcome_list,
        "languages": language_list,
        "unconsumed": unconsumed_list,
        "daily": daily_list,
        "health": health_out,
    }


# ---- data access ------------------------------------------------------------------------------------------------

def _rpc_all(db, name: str, params: Dict[str, Any], page: int = RPC_PAGE) -> List[Dict[str, Any]]:
    """Call a set-returning function and read ALL rows (PostgREST caps one response at `page` rows)."""
    rows: List[Dict[str, Any]] = []
    start = 0
    while True:
        res = db.rpc(name, params).range(start, start + page - 1).execute()
        chunk = getattr(res, "data", None) or []
        rows.extend(chunk)
        if len(chunk) < page:
            return rows
        start += page


def _rpc_value(db, name: str, params: Dict[str, Any]) -> Any:
    """Call a function that returns a single value (json object, scalar or array)."""
    res = db.rpc(name, params).execute()
    return getattr(res, "data", None)


def _tracking_started(db) -> Optional[str]:
    override = (os.getenv("INSIGHTS_TRACKING_STARTED_AT") or "").strip()
    if override:
        try:
            return datetime.fromisoformat(override.replace("Z", "+00:00")).astimezone(timezone.utc).isoformat()
        except ValueError:
            logger.warning("INSIGHTS_TRACKING_STARTED_AT is not an ISO timestamp; ignored")
    try:
        value = _rpc_value(db, "insights_v2_tracking_started", {})
        return str(value) if value else None
    except Exception as exc:
        logger.warning("tracking start lookup failed: %s", exc)
        return None


def _filter_params(company_id, surface, language, exclude_internal) -> Dict[str, Any]:
    return {
        "p_company": company_id,
        "p_surface": surface,
        "p_language": language,
        "p_exclude_internal": bool(exclude_internal),
        "p_internal_domains": internal_domains(),
    }


def _meta(days_span, p_from, p_to, custom, company_id, surface, language, exclude_internal, tz, now, tracking) -> Dict[str, Any]:
    return {
        "days": days_span,
        "from": p_from.isoformat(),
        "to": p_to.isoformat(),
        "custom_range": custom,
        "company_id": company_id,
        "surface": surface,
        "language": language,
        "exclude_internal": bool(exclude_internal),
        "timezone": tz,
        "generated_at": now.isoformat(),
        "tracking_started_at": tracking,
    }


def fetch_content_insights(
    company_id: Optional[str],
    days: int,
    surface: Optional[str],
    language: Optional[str] = None,
    exclude_internal: bool = True,
    tz: str = DEFAULT_TIMEZONE,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    from utils.auth_bridge import get_service_supabase_client

    now = now or datetime.now(timezone.utc)
    p_from, p_to, weekday_counts, custom, span = resolve_window(days, date_from, date_to, tz, now)
    base = {**_filter_params(company_id, surface, language, exclude_internal),
            "p_from": p_from.isoformat(), "p_to": p_to.isoformat()}

    db = get_service_supabase_client()
    tracking = _tracking_started(db)
    outcome_params = {**base, "p_tracking_from": tracking}

    health = _rpc_value(db, "insights_v2_health", {
        "p_company": company_id, "p_surface": surface,
        "p_exclude_internal": bool(exclude_internal), "p_internal_domains": internal_domains(),
        "p_tz": tz, "p_now": now.isoformat(),
    })

    data = shape_content_response(
        consumption=_rpc_all(db, "insights_v2_consumption", base),
        peak=_rpc_all(db, "insights_v2_peak_times", {**base, "p_tz": tz}),
        outcomes=_rpc_all(db, "insights_v2_outcomes", outcome_params),
        summary=_rpc_all(db, "insights_v2_summary", base),
        languages=_rpc_all(db, "insights_v2_languages", base),
        unconsumed=_rpc_all(db, "insights_v2_unconsumed", base),
        daily=_rpc_all(db, "insights_v2_daily", {**base, "p_tz": tz}),
        health=health,
        weekday_counts=weekday_counts,
    )
    data["meta"] = _meta(span, p_from, p_to, custom, company_id, surface, language, exclude_internal, tz, now, tracking)
    return data


def fetch_module_detail(
    processed_module_id: str,
    company_id: Optional[str],
    days: int,
    surface: Optional[str],
    language: Optional[str] = None,
    exclude_internal: bool = True,
    tz: str = DEFAULT_TIMEZONE,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    from utils.auth_bridge import get_service_supabase_client

    now = now or datetime.now(timezone.utc)
    p_from, p_to, _counts, custom, span = resolve_window(days, date_from, date_to, tz, now)
    db = get_service_supabase_client()
    raw = _rpc_value(db, "insights_v2_module_detail", {
        "p_module": processed_module_id, **_filter_params(company_id, surface, language, exclude_internal),
        "p_from": p_from.isoformat(), "p_to": p_to.isoformat(), "p_tz": tz,
    })
    raw = raw if isinstance(raw, dict) else {}
    shaped = shape_module_detail(processed_module_id, raw)
    shaped["meta"] = _meta(span, p_from, p_to, custom, company_id, surface, language, exclude_internal, tz, now, None)
    return shaped


def shape_module_detail(processed_module_id: str, raw: Dict[str, Any]) -> Dict[str, Any]:
    """Pure: the module-detail jsonb -> the contract shape (always all keys)."""
    def rows(key: str) -> List[Dict[str, Any]]:
        v = raw.get(key)
        return v if isinstance(v, list) else []

    return {
        "processed_module_id": str(processed_module_id),
        "module_title": raw.get("module_title"),
        "by_format": [
            {"content_type": r.get("content_type"), "learners": _num(r.get("learners")) or 0,
             "sessions": _num(r.get("sessions")) or 0, "total_seconds": _num(r.get("total_seconds")) or 0,
             "avg_watched_pct": _num(r.get("avg_watched_pct")), "avg_progress_pct": _num(r.get("avg_progress_pct")),
             "completion_pct": _num(r.get("completion_pct"))}
            for r in rows("by_format")
        ],
        "languages": [
            {"language": r.get("language"), "content_type": r.get("content_type"),
             "learners": _num(r.get("learners")) or 0, "sessions": _num(r.get("sessions")) or 0,
             "total_seconds": _num(r.get("total_seconds")) or 0, "avg_watched_pct": _num(r.get("avg_watched_pct"))}
            for r in rows("languages")
        ],
        "surfaces": [
            {"surface": r.get("surface"), "content_type": r.get("content_type"),
             "sessions": _num(r.get("sessions")) or 0, "learners": _num(r.get("learners")) or 0}
            for r in rows("surfaces")
        ],
        "daily": [
            {"day": r.get("day"), "content_type": r.get("content_type"), "sessions": _num(r.get("sessions")) or 0,
             "learners": _num(r.get("learners")) or 0, "total_seconds": _num(r.get("total_seconds")) or 0}
            for r in rows("daily")
        ],
        "hours": [
            {"hour": r.get("hour"), "content_type": r.get("content_type"), "sessions": _num(r.get("sessions")) or 0}
            for r in rows("hours")
        ],
    }


def list_companies() -> List[Dict[str, Any]]:
    from utils.auth_bridge import get_service_supabase_client

    res = get_service_supabase_client().table("companies").select("company_id, name").order("name").execute()
    return [{"company_id": r["company_id"], "name": r.get("name")} for r in (getattr(res, "data", None) or [])]


def list_languages() -> List[str]:
    from utils.auth_bridge import get_service_supabase_client

    try:
        value = _rpc_value(get_service_supabase_client(), "insights_v2_language_options", {})
        return [str(v) for v in value] if isinstance(value, list) else []
    except Exception as exc:
        logger.warning("language options failed: %s", exc)
        return []
