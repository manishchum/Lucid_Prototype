"""
Signed identity claims for Supabase row-level security.

The backend has already verified who the caller is (Firebase token -> user_id, company_id). It sends
that identity to PostgREST in a single header that the database can VERIFY, instead of the raw
``x-user-id`` / ``x-company-id`` headers anyone holding the public anon key could forge:

    x-lucid-claims: v1.<kid>.<user_id>.<company_id>.<exp>.<sig>
    sig = base64url( HMAC-SHA256( secret(kid), "v1.<kid>.<user_id>.<company_id>.<exp>" ) )   # no padding

The matching verifier is ``private.verified_claims()`` in migrations/20261209_01_signed_identity_claims.sql.
The secret lives in Supabase Vault (name ``lucid_claims_<kid>``) and in the backend environment
(``SUPABASE_CLAIMS_SECRET`` + ``SUPABASE_CLAIMS_KID``); it is never committed.
"""
import base64
import hashlib
import hmac
import logging
import os
import re
import time
from typing import Optional

logger = logging.getLogger("lucid.identity_claims")

CLAIMS_HEADER = "x-lucid-claims"
CLAIMS_TTL_SECONDS = 600           # lifetime of one signed header
CLAIMS_REFRESH_MARGIN_SECONDS = 120  # rebuild a cached client this long before its claim expires
_KID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")   # must not contain '.', the field separator
_warned_missing_secret = False


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def sign_identity_claim(
    user_id: str,
    company_id: Optional[str],
    *,
    secret: str,
    kid: str,
    now: Optional[float] = None,
    ttl_seconds: int = CLAIMS_TTL_SECONDS,
) -> tuple:
    """Return ``(header_value, expires_at_epoch)``."""
    if not secret:
        raise ValueError("signing secret is empty")
    if not _KID_RE.match(kid or ""):
        raise ValueError("invalid key id")
    user = str(user_id or "")
    company = str(company_id or "")
    if not user or "." in user or "." in company:
        raise ValueError("invalid identity")
    exp = int((now if now is not None else time.time()) + ttl_seconds)
    message = f"v1.{kid}.{user}.{company}.{exp}"
    sig = _b64url(hmac.new(secret.encode("utf-8"), message.encode("utf-8"), hashlib.sha256).digest())
    return f"{message}.{sig}", exp


def build_claims_header(user_id: Optional[str], company_id: Optional[str]) -> Optional[tuple]:
    """
    SECURITY: only call this for an identity the backend VERIFIED itself (valid Firebase token or the
    internal worker token). Never for a user id or company id taken from a request header. The caller
    (``get_user_supabase_client``) enforces this with the context's ``verified`` flag.

    Signed header for this identity using the configured secret, as ``(value, expires_at)``; ``None``
    when no user or no secret is configured (the caller then falls back to the legacy headers, which the
    database still accepts until the cutover migration is applied).
    """
    global _warned_missing_secret
    if not user_id:
        return None
    secret = os.getenv("SUPABASE_CLAIMS_SECRET", "")
    kid = os.getenv("SUPABASE_CLAIMS_KID", "k1")
    if not secret:
        if not _warned_missing_secret:
            _warned_missing_secret = True
            logger.error(
                "SUPABASE_CLAIMS_SECRET is not set: database identity is NOT signed. This only works while "
                "the database still accepts unsigned headers; set it before applying the cutover migration."
            )
        return None
    try:
        return sign_identity_claim(user_id, company_id, secret=secret, kid=kid)
    except ValueError as exc:
        logger.error("Could not sign identity claim: %s", exc)
        return None
