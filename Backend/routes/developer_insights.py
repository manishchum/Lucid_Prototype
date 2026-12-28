import asyncio
import logging
import os
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from utils.auth import RequestAuth, get_request_auth_required
from utils.db.permissions import check_user_permission
from utils.redis_client import get_cache, set_cache

logger = logging.getLogger("lucid.developer_insights")

router = APIRouter(prefix="/api/developer/insights", tags=["developer-insights"])


def _allowed_email_domains() -> set:
    raw = os.getenv("INSIGHTS_ALLOWED_EMAIL_DOMAINS", "workfloww.ai")
    return {d.strip().lower().lstrip("@") for d in raw.split(",") if d.strip()}


def _email_in_allowed_domain(email: Optional[str]) -> bool:
    """Exact domain match only (no subdomains, no look-alikes such as 'xworkfloww.ai')."""
    if not email or "@" not in email:
        return False
    return email.strip().lower().rsplit("@", 1)[1] in _allowed_email_domains()


def _lookup_db_email(user_id: str) -> Optional[str]:
    from utils.auth_bridge import get_service_supabase_client

    res = get_service_supabase_client().table("users").select("email").eq("user_id", user_id).maybe_single().execute()
    return (getattr(res, "data", None) or {}).get("email")


async def _is_internal_staff(auth_ctx: RequestAuth) -> bool:
    """
    Defence in depth on top of the DEVELOPER role: the provider-verified token email AND the email
    stored for the user must both be in the internal domain, so a wrongly granted role is not enough.
    """
    # Fail closed: a verified token is required, and its email must be verified by the provider
    # (an unverified address can be typed by anyone). The stored email below is only a second check.
    if not auth_ctx.claims or auth_ctx.claims.get("email_verified") is not True:
        return False
    if not _email_in_allowed_domain(auth_ctx.email):
        return False
    try:
        db_email = await asyncio.to_thread(_lookup_db_email, auth_ctx.user_id)
    except Exception:
        return False                      # fail closed
    return _email_in_allowed_domain(db_email)


async def require_developer(auth_ctx: RequestAuth = Depends(get_request_auth_required)) -> RequestAuth:
    """Internal staff only (DEVELOPER role AND internal email). Anyone else gets 403."""
    if not auth_ctx.user_id or not await check_user_permission(auth_ctx.user_id, "developer"):
        raise HTTPException(status_code=403, detail="Developer access required")
    if not await _is_internal_staff(auth_ctx):
        logger.warning("insights denied: developer role without internal email, user=%s", auth_ctx.user_id)
        raise HTTPException(status_code=403, detail="Developer access required")
    return auth_ctx


@router.get("/filters")
async def get_filters(auth_ctx: RequestAuth = Depends(require_developer)):
    from services.developer_insights_service import list_companies, ALLOWED_DAYS

    try:
        companies = await asyncio.to_thread(list_companies)
    except Exception as exc:
        logger.error("insights filters failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load filters")
    return {"companies": companies, "days": list(ALLOWED_DAYS), "surfaces": ["web", "mobile"]}


@router.get("/content")
async def get_content_insights(
    company_id: Optional[UUID] = Query(None, description="Omit for all companies"),
    days: int = Query(30, description="7, 30 or 90"),
    surface: Optional[Literal["web", "mobile"]] = Query(None),
    auth_ctx: RequestAuth = Depends(require_developer),
):
    from services.developer_insights_service import (
        ALLOWED_DAYS, CACHE_TTL_SECONDS, fetch_content_insights,
    )

    if days not in ALLOWED_DAYS:
        raise HTTPException(status_code=422, detail=f"days must be one of {list(ALLOWED_DAYS)}")

    company = str(company_id) if company_id else None
    logger.info("content insights viewed by=%s company=%s days=%s surface=%s",
                auth_ctx.user_id, company, days, surface)

    cache_key = f"dev_insights:content:{company or 'all'}:{days}:{surface or 'all'}"
    cached = get_cache(cache_key)
    if cached:
        return cached

    try:
        data = await asyncio.to_thread(fetch_content_insights, company, days, surface)
    except Exception as exc:
        logger.error("content insights failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load content insights")

    set_cache(cache_key, data, ttl=CACHE_TTL_SECONDS)
    return data
