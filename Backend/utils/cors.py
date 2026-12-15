import re
from typing import Iterable, Pattern


_LOCALHOST_REGEX = r"^http://([a-z0-9-]+\.)?localhost(:\d+)?$"


def _normalize_domain_entry(raw: str) -> str:
    domain = raw.strip().lower()
    if not domain:
        return ""
    for prefix in ("https://", "http://"):
        if domain.startswith(prefix):
            domain = domain[len(prefix):]
    domain = domain.split("/")[0].split(":")[0]
    if domain.startswith("*."):
        domain = domain[2:]
    return domain.lstrip(".")


def build_cors_origin_regex(domains_csv: str) -> str:
    """Build a CORS origin regex allowing single-label HTTPS subdomains for configured domains plus localhost."""
    domains = []
    for part in (domains_csv or "").split(","):
        cleaned = _normalize_domain_entry(part)
        if cleaned:
            domains.append(re.escape(cleaned))

    if not domains:
        return _LOCALHOST_REGEX

    domain_group = "|".join(domains)
    return rf"^https://([a-z0-9-]+\.)?({domain_group})$|{_LOCALHOST_REGEX}"


def is_cors_origin_allowed(
    origin: str,
    allowed_origins: Iterable[str],
    origin_regex: Pattern[str],
) -> bool:
    """Return True if origin matches exact allowed_origins or the compiled origin_regex."""
    if not origin:
        return False
    norm_origin = origin.rstrip("/")
    return norm_origin in allowed_origins or bool(origin_regex.match(norm_origin))
