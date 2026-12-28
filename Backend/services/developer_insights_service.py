"""
Developer "Content Insights": calls the aggregate SQL functions and shapes the result for the page.
Aggregates only: no learner names/emails ever leave this module.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger("lucid.developer_insights")

ALLOWED_DAYS = (7, 30, 90)
FORMAT_GROUPS = ("podcast_only", "video_only", "both", "neither")
CACHE_TTL_SECONDS = 60


def _empty_group() -> Dict[str, Any]:
    return {"learners": 0, "quizzed": 0, "passed": 0, "pass_rate": None, "avg_score_pct": None}


def shape_content_response(
    consumption: List[Dict[str, Any]],
    peak: List[Dict[str, Any]],
    outcomes: List[Dict[str, Any]],
    summary: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Pure: raw SQL rows -> the JSON the page consumes. Empty inputs give valid zeroed structures."""
    modules: Dict[str, Dict[str, Any]] = {}
    for r in consumption or []:
        pm = str(r["processed_module_id"])
        m = modules.setdefault(pm, {
            "processed_module_id": pm,
            "module_title": r.get("module_title"),
            "podcast": None,
            "video": None,
            "total_sessions": 0,
            "total_seconds": 0,
        })
        fmt = {
            "learners": r.get("learners", 0),
            "sessions": r.get("sessions", 0),
            "total_seconds": r.get("total_seconds", 0),
            "avg_seconds": r.get("avg_seconds"),
            "avg_progress_pct": r.get("avg_progress_pct"),   # furthest point reached (skips raise it)
            "avg_watched_pct": r.get("avg_watched_pct"),     # time actually played (skips do not)
            "completion_pct": r.get("completion_pct"),
            "completed_sessions": r.get("completed_sessions", 0),
            "avg_content_seconds": r.get("avg_content_seconds"),
        }
        if r.get("content_type") in ("podcast", "video"):
            m[r["content_type"]] = fmt
            m["total_sessions"] += fmt["sessions"] or 0
            m["total_seconds"] += fmt["total_seconds"] or 0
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
                "learners": r.get("learners", 0),
                "quizzed": r.get("quizzed", 0),
                "passed": r.get("passed", 0),
                "pass_rate": r.get("pass_rate"),
                "avg_score_pct": r.get("avg_score_pct"),
            }
    outcome_list = sorted(out_by_mod.values(), key=lambda o: o["module_title"] or "")

    summary_by_type = {"podcast": None, "video": None, "all": None}
    for r in summary or []:
        if r.get("content_type") in summary_by_type:
            summary_by_type[r["content_type"]] = {
                "sessions": r.get("sessions", 0),
                "learners": r.get("learners", 0),
                "total_seconds": r.get("total_seconds", 0),
                "avg_seconds": r.get("avg_seconds"),
                "avg_progress_pct": r.get("avg_progress_pct"),
                "avg_watched_pct": r.get("avg_watched_pct"),
                "completion_pct": r.get("completion_pct"),
            }
    zero = {"sessions": 0, "learners": 0, "total_seconds": 0, "avg_seconds": None,
            "avg_progress_pct": None, "avg_watched_pct": None, "completion_pct": None}
    for k in summary_by_type:
        summary_by_type[k] = summary_by_type[k] or dict(zero)

    peak_list = [
        {"dow": r["dow"], "hour": r["hour"], "content_type": r["content_type"],
         "sessions": r.get("sessions", 0), "learners": r.get("learners", 0)}
        for r in (peak or [])
    ]

    return {
        "summary": summary_by_type,
        "modules": module_list,
        "peak_times": peak_list,
        "outcomes": outcome_list,
    }


def _rpc_rows(db, name: str, params: Dict[str, Any]) -> List[Dict[str, Any]]:
    res = db.rpc(name, params).execute()
    return getattr(res, "data", None) or []


def fetch_content_insights(
    company_id: Optional[str],
    days: int,
    surface: Optional[str],
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    from utils.auth_bridge import get_service_supabase_client

    now = now or datetime.now(timezone.utc)
    p_to = now
    p_from = now - timedelta(days=days)
    params = {
        "p_company": company_id,
        "p_from": p_from.isoformat(),
        "p_to": p_to.isoformat(),
        "p_surface": surface,
    }
    db = get_service_supabase_client()
    data = shape_content_response(
        _rpc_rows(db, "insights_module_consumption", params),
        _rpc_rows(db, "insights_peak_times", params),
        _rpc_rows(db, "insights_format_outcomes", params),
        _rpc_rows(db, "insights_format_summary", params),
    )
    data["meta"] = {
        "days": days,
        "from": p_from.isoformat(),
        "to": p_to.isoformat(),
        "company_id": company_id,
        "surface": surface,
        "timezone": "Asia/Kolkata",
        "generated_at": now.isoformat(),
    }
    return data


def list_companies() -> List[Dict[str, Any]]:
    from utils.auth_bridge import get_service_supabase_client

    res = get_service_supabase_client().table("companies").select("company_id, name").order("name").execute()
    return [{"company_id": r["company_id"], "name": r.get("name")} for r in (getattr(res, "data", None) or [])]
