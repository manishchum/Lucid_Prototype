"""Claims version counters: how a change to a user or company takes effect on the very next request.

Two monotonic Redis counters:
    lucid:ver:user:<user_id>        bumped when the user is deactivated/reactivated/moved, or their role changes
    lucid:ver:company:<company_id>  bumped when the company is deactivated, or its add-ons/tier change

`current_cv(user_id, company_id)` is their sum, one MGET round trip. Every bump strictly increases the sum, so
"sum unchanged" means "nothing changed". Identity caches and (later) token claims store the sum they were built
from; a different sum means "stale, rebuild from the database".

Failure policy: Redis errors return None ("unknown"). Callers fail OPEN on unknown (keep using the cached entry,
which is bounded by its own TTL) so a Redis outage never locks everyone out, and bumps never raise.
"""
from __future__ import annotations

import logging
from typing import Optional

logger = logging.getLogger(__name__)

USER_KEY = "lucid:ver:user:{}"
COMPANY_KEY = "lucid:ver:company:{}"


def _redis():
    from utils.redis_client import redis_client

    return redis_client


def bump_user(user_id: Optional[str]) -> None:
    if not user_id:
        return
    try:
        _redis().incr(USER_KEY.format(user_id))
    except Exception as exc:
        logger.warning("claims_version: could not bump user %s: %s", user_id, exc)


def bump_company(company_id: Optional[str]) -> None:
    if not company_id:
        return
    try:
        _redis().incr(COMPANY_KEY.format(company_id))
    except Exception as exc:
        logger.warning("claims_version: could not bump company %s: %s", company_id, exc)


def current_cv(user_id: Optional[str], company_id: Optional[str]) -> Optional[int]:
    """Sum of the user and company counters, or None when Redis cannot be read (unknown)."""
    if not user_id:
        return None
    try:
        keys = [USER_KEY.format(user_id)]
        if company_id:
            keys.append(COMPANY_KEY.format(company_id))
        values = _redis().mget(keys)
        return sum(int(v) for v in values if v is not None)
    except Exception as exc:
        logger.debug("claims_version: read failed: %s", exc)
        return None
