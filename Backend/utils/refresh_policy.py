"""Phase 3c: `/api/auth/refresh` and backend-minted bearer tokens.

Before: `/api/auth/refresh` accepted ANY token the API accepted (a Firebase ID token or a token it had
minted itself) and answered with a new 1-hour token signed with SUPABASE_JWT_SECRET. The new token is
accepted as a bearer on every route, so one captured token could be chained forever: no jti
revocation, no Firebase revocation, no claims-version check. The only gate was `users.is_active`.

All switches default OFF (no behaviour change until turned on):

  AUTH_REFRESH_NO_CHAIN=true          /refresh only accepts a real Firebase ID token. A token the backend
                                      minted cannot be exchanged for another one (403 REFRESH_CHAIN_REFUSED).
  AUTH_REFRESH_RETIRED=true           /refresh answers 410 REFRESH_RETIRED. Clients refresh the Firebase ID
                                      token (getIdToken(true)) instead.
  AUTH_ACCEPT_BACKEND_TOKENS=false    backend-minted tokens stop working as an API bearer on every route
                                      (HTTP, WebSocket); only Firebase ID tokens are accepted.
                                      Unset or true = old behaviour.

Rollout order: NO_CHAIN first (cheap, nearly invisible), then check that nothing still sends a minted
token, then ACCEPT_BACKEND_TOKENS=false, then RETIRED.
"""
import os
from typing import Any, Dict, Optional

BACKEND_TOKEN_ISSUER = "lucid-backend"


def _flag(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes")


def refresh_no_chain_enabled() -> bool:
    return _flag("AUTH_REFRESH_NO_CHAIN", "false")


def refresh_retired() -> bool:
    return _flag("AUTH_REFRESH_RETIRED", "false")


def backend_tokens_accepted() -> bool:
    return _flag("AUTH_ACCEPT_BACKEND_TOKENS", "true")


def is_backend_minted(claims: Optional[Dict[str, Any]]) -> bool:
    """True when the verified claims belong to a token this backend signed (not a Firebase ID token)."""
    return bool(claims) and claims.get("iss") == BACKEND_TOKEN_ISSUER
