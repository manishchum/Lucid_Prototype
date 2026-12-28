import asyncio
import logging
from typing import Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from utils.auth import RequestAuth, get_request_auth_required
from utils.db.permissions import check_user_permission
from utils.redis_client import get_cache, set_cache

logger = logging.getLogger("lucid.developer_insights")

router = APIRouter(prefix="/api/developer/insights", tags=["developer-insights"])


async def require_developer(auth_ctx: RequestAuth = Depends(get_request_auth_required)) -> RequestAuth:
    """Internal staff only. Any other caller gets 403 (the page's own gate is cosmetic)."""
    if not auth_ctx.user_id or not await check_user_permission(auth_ctx.user_id, "developer"):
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
