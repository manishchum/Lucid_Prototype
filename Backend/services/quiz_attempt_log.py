"""
Append-only quiz attempt log for content insights.

employee_assessments is upserted on (user, assessment), so a retake overwrites the earlier result.
This table keeps every attempt so the insights page can reason about retakes. Best effort: it must
never affect the learner's quiz submission.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger("lucid.quiz_attempt_log")


def build_attempt_row(
    user_id: str,
    processed_module_id: str,
    assessment_id: Optional[str],
    assessment_type: Optional[str],
    score: int,
    max_score: int,
    pass_status: Optional[bool],
    company_id: Optional[str],
) -> dict:
    """Pure: one attempt row."""
    pct = round(score * 100.0 / max_score, 1) if max_score else 0.0
    return {
        "user_id": str(user_id),
        "company_id": str(company_id) if company_id else None,
        "processed_module_id": str(processed_module_id),
        "assessment_id": str(assessment_id) if assessment_id else None,
        "assessment_type": assessment_type,
        "score": int(score),
        "max_score": int(max_score),
        "score_pct": pct,
        "passed": pass_status if isinstance(pass_status, bool) else None,
    }


def log_quiz_attempt(
    user_id: str,
    processed_module_id: str,
    assessment_id: Optional[str],
    assessment_type: Optional[str],
    score: int,
    max_score: int,
    pass_status: Optional[bool],
    company_id: Optional[str] = None,
) -> bool:
    """Insert one attempt. Never raises. Returns True when stored."""
    try:
        from utils.auth_bridge import get_service_supabase_client

        row = build_attempt_row(
            user_id, processed_module_id, assessment_id, assessment_type, score, max_score, pass_status, company_id
        )
        get_service_supabase_client().table("quiz_attempt_log").insert(row).execute()
        return True
    except Exception as exc:
        logger.warning("quiz attempt log failed: %s", exc)
        return False
