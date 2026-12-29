import asyncio
import logging
import os
from datetime import date
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from utils.auth import RequestAuth, get_request_auth_required
from utils.db.permissions import check_user_permission
from utils.redis_client import get_cache, set_cache

logger = logging.getLogger("lucid.developer_insights")

router = APIRouter(prefix="/api/developer/insights", tags=["developer-insights"])

LANGUAGE_PATTERN = r"^[A-Za-z0-9_\-]{1,32}$"


def _denied(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=403, detail={"code": code, "message": message})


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


def _live_developer_level(user_id: str) -> int:
    """Highest level among the user's LIVE (active, unexpired) role assignments, read fresh."""
    from utils.auth_bridge import get_service_supabase_client
    from utils.db.role_grant_guard import requester_max_level

    return requester_max_level(get_service_supabase_client(), user_id)


async def _internal_staff_denial(auth_ctx: RequestAuth) -> Optional[HTTPException]:
    """
    Defence in depth on top of the DEVELOPER role: the provider-verified token email AND the email
    stored for the user must both be in the internal domain, so a wrongly granted role is not enough.
    Returns None when allowed, else the 403 to raise (fail closed).
    """
    if not auth_ctx.claims or auth_ctx.claims.get("email_verified") is not True:
        return _denied("email_unverified", "Verify your email address to open this page.")
    if not _email_in_allowed_domain(auth_ctx.email):
        return _denied("not_internal_domain", "This page is for internal staff accounts only.")
    try:
        db_email = await asyncio.to_thread(_lookup_db_email, auth_ctx.user_id)
    except Exception:
        return _denied("not_internal_domain", "This page is for internal staff accounts only.")   # fail closed
    if not _email_in_allowed_domain(db_email):
        return _denied("not_internal_domain", "This page is for internal staff accounts only.")
    return None


async def _is_internal_staff(auth_ctx: RequestAuth) -> bool:
    return await _internal_staff_denial(auth_ctx) is None


async def require_developer(auth_ctx: RequestAuth = Depends(get_request_auth_required)) -> RequestAuth:
    """Internal staff only (live DEVELOPER role AND internal email). Anyone else gets 403."""
    not_developer = _denied("not_developer", "You need the Developer role to open this page.")
    if not auth_ctx.user_id or not await check_user_permission(auth_ctx.user_id, "developer"):
        raise not_developer
    # check_user_permission ignores expires_at; re-check against the live (unexpired) assignments.
    from utils.db.role_grant_guard import DEVELOPER_LEVEL

    try:
        level = await asyncio.to_thread(_live_developer_level, auth_ctx.user_id)
    except Exception as exc:
        logger.error("insights live-role check failed: %s", exc)
        raise not_developer                                  # fail closed
    if level < DEVELOPER_LEVEL:
        logger.warning("insights denied: developer role expired or inactive, user=%s", auth_ctx.user_id)
        raise not_developer
    denial = await _internal_staff_denial(auth_ctx)
    if denial is not None:
        logger.warning("insights denied: developer role without internal email, user=%s", auth_ctx.user_id)
        raise denial
    return auth_ctx


def _validate_filters(days: int, date_from: Optional[date], date_to: Optional[date], tz: str):
    from services.developer_insights_service import (
        ALLOWED_DAYS, MAX_RANGE_DAYS, TIMEZONE_IDS, WindowError, resolve_window,
    )

    if tz not in TIMEZONE_IDS:
        raise HTTPException(status_code=422, detail="Unknown timezone")
    custom = date_from is not None or date_to is not None
    if not custom and days not in ALLOWED_DAYS:
        raise HTTPException(status_code=422, detail=f"days must be one of {list(ALLOWED_DAYS)}")
    try:
        resolve_window(days if days in ALLOWED_DAYS else ALLOWED_DAYS[1], date_from, date_to, tz)
    except WindowError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return MAX_RANGE_DAYS


@router.get("/filters")
async def get_filters(auth_ctx: RequestAuth = Depends(require_developer)):
    from services.developer_insights_service import (
        ALLOWED_DAYS, DEFAULT_TIMEZONE, MAX_RANGE_DAYS, TIMEZONES, list_companies, list_languages,
    )

    try:
        companies = await asyncio.to_thread(list_companies)
    except Exception as exc:
        logger.error("insights filters failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load filters")
    languages = await asyncio.to_thread(list_languages)          # best effort: [] on failure
    return {
        "companies": companies,
        "days": list(ALLOWED_DAYS),
        "surfaces": ["web", "mobile"],
        "languages": languages,
        "timezones": TIMEZONES,
        "default_timezone": DEFAULT_TIMEZONE,
        "max_range_days": MAX_RANGE_DAYS,
    }


@router.get("/content")
async def get_content_insights(
    company_id: Optional[UUID] = Query(None, description="Omit for all companies"),
    days: int = Query(30, description="7, 30 or 90 (ignored when date_from/date_to are given)"),
    date_from: Optional[date] = Query(None, description="YYYY-MM-DD, inclusive; use with date_to"),
    date_to: Optional[date] = Query(None, description="YYYY-MM-DD, inclusive; use with date_from"),
    surface: Optional[Literal["web", "mobile"]] = Query(None),
    language: Optional[str] = Query(None, pattern=LANGUAGE_PATTERN),
    exclude_internal: bool = Query(True, description="Drop internal staff accounts"),
    tz: str = Query("Asia/Kolkata", description="IANA timezone from the allow-list"),
    auth_ctx: RequestAuth = Depends(require_developer),
):
    from services.developer_insights_service import CACHE_TTL_SECONDS, fetch_content_insights

    _validate_filters(days, date_from, date_to, tz)

    company = str(company_id) if company_id else None
    logger.info("content insights viewed by=%s company=%s days=%s from=%s to=%s surface=%s lang=%s internal_excluded=%s tz=%s",
                auth_ctx.user_id, company, days, date_from, date_to, surface, language, exclude_internal, tz)

    cache_key = (f"dev_insights:content:v2:{company or 'all'}:{days}:{date_from}:{date_to}:"
                 f"{surface or 'all'}:{language or 'all'}:{int(exclude_internal)}:{tz}")
    cached = get_cache(cache_key)
    if cached:
        return cached

    try:
        data = await asyncio.to_thread(
            fetch_content_insights, company, days, surface, language, exclude_internal, tz, date_from, date_to
        )
    except Exception as exc:
        logger.error("content insights failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load content insights")

    set_cache(cache_key, data, ttl=CACHE_TTL_SECONDS)
    return data


@router.get("/modules/{processed_module_id}")
async def get_module_insights(
    processed_module_id: UUID,
    company_id: Optional[UUID] = Query(None),
    days: int = Query(30),
    date_from: Optional[date] = Query(None),
    date_to: Optional[date] = Query(None),
    surface: Optional[Literal["web", "mobile"]] = Query(None),
    language: Optional[str] = Query(None, pattern=LANGUAGE_PATTERN),
    exclude_internal: bool = Query(True),
    tz: str = Query("Asia/Kolkata"),
    auth_ctx: RequestAuth = Depends(require_developer),
):
    from services.developer_insights_service import CACHE_TTL_SECONDS, fetch_module_detail

    _validate_filters(days, date_from, date_to, tz)

    company = str(company_id) if company_id else None
    module = str(processed_module_id)
    cache_key = (f"dev_insights:module:v2:{module}:{company or 'all'}:{days}:{date_from}:{date_to}:"
                 f"{surface or 'all'}:{language or 'all'}:{int(exclude_internal)}:{tz}")
    cached = get_cache(cache_key)
    if cached:
        return cached

    try:
        data = await asyncio.to_thread(
            fetch_module_detail, module, company, days, surface, language, exclude_internal, tz, date_from, date_to
        )
    except Exception as exc:
        logger.error("module insights failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not load module insights")

    set_cache(cache_key, data, ttl=CACHE_TTL_SECONDS)
    return data
