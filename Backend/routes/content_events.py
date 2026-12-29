from datetime import datetime
from typing import List, Literal, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from utils.auth import RequestAuth, get_request_auth_required

router = APIRouter(prefix="/api/content-events", tags=["content-events"])

MAX_EVENTS_PER_BATCH = 20


class ContentSessionIn(BaseModel):
    """Cumulative summary of one podcast/video play session (re-sent as it grows)."""
    session_id: str = Field(..., min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    processed_module_id: UUID
    content_type: Literal["podcast", "video"]
    surface: Literal["web", "mobile"]
    language: Optional[str] = Field("en", max_length=32)
    app_version: Optional[str] = Field(None, max_length=32)
    started_at: Optional[datetime] = None
    watched_seconds: int = Field(0, ge=0, le=86400)
    content_duration_seconds: int = Field(0, ge=0, le=86400)
    max_position_seconds: int = Field(0, ge=0, le=86400)
    reached_end: bool = False


class ContentEventsRequest(BaseModel):
    events: List[ContentSessionIn] = Field(..., min_length=1, max_length=MAX_EVENTS_PER_BATCH)
    # Device clock at the moment of this request. Lets the server correct a skewed started_at. Optional (old apps omit it).
    client_sent_at: Optional[datetime] = None


@router.post("")
async def record_content_sessions(
    request: ContentEventsRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    """
    Record podcast/video play sessions for the authenticated learner.
    The user is always taken from the token, never from the request body.
    """
    if not auth_ctx.user_id:
        raise HTTPException(status_code=401, detail="Authentication required")

    from services.content_events_service import enforce_ingest_limits, ingest_sessions

    enforce_ingest_limits(auth_ctx.user_id, len(request.events))

    events = [e.model_dump() for e in request.events]
    try:
        result = await ingest_sessions(
            auth_ctx.user_id, auth_ctx.company_id, events, client_sent_at=request.client_sent_at
        )
    except Exception as exc:
        import logging
        logging.getLogger("lucid.content_events").error("ingest failed: %s", exc)
        raise HTTPException(status_code=500, detail="Could not record content events")
    return result
