import ipaddress
from typing import Optional
from fastapi import HTTPException, Request
from utils.redis_client import redis_client


LIMITS = {
    "assistant": {
        "limit": 3,
        "window": 60,          # 30 requests/min
    },
    "tts": {
        "limit": 10,
        "window": 3600,        # 10/hour
    },
    "gpt-feedback": {
        "limit": 60,
        "window": 3600,        # 60/hour, AI quiz feedback only
    },
    "submit-assessment": {
        "limit": 10,
        "window": 60,          # abuse guard on quiz submissions
    },
    "training-plan": {
        "limit": 10,
        "window": 3600,        # 10/hour
    },
    "image-analysis": {
        "limit": 1,
        "window": 86400,       # 50/day
    },
    "default": {
        "limit": 60,
        "window": 60,
    },
    "module-chat": {
        "limit": 10,
        "window": 3600,
    },
    "speech-to-text": {
        "limit": 10,
        "window": 3600,
    },
    "client-logs": {
        "limit": 30,
        "window": 60,          # 30 requests/min per IP
    },
    "auth-send-otp": {
        "limit": 30,
        "window": 60,          # per IP: an office or team shares one address
    },
    "auth-send-otp-hourly": {
        "limit": 200,
        "window": 3600,        # per IP
    },
    "auth-send-otp-global": {
        "limit": 60,
        "window": 60,          # all SMS together, to protect the SMS bill
    },
    "send-otp": {
        "limit": 5,
        "window": 60,
    },
    "auth-verify-otp": {
        "limit": 60,
        "window": 60,          # per IP; each code still allows only 5 wrong guesses
    },
    "verify-otp": {
        "limit": 10,
        "window": 60,
    },
}


# https://www.cloudflare.com/ips/ (fetched 2026-12-30)
CLOUDFLARE_RANGES = tuple(ipaddress.ip_network(n) for n in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32",
))


# A proxy or tunnel running next to the server. Listed explicitly: ipaddress.is_private is much wider.
LOCAL_RANGES = tuple(ipaddress.ip_network(n) for n in (
    "127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "::1/128", "fc00::/7",
))


def _forwarded_hops(request: Request) -> list:
    return [h.strip() for h in (request.headers.get("x-forwarded-for") or "").split(",") if h.strip()]


def _connecting_ip(request: Request) -> str:
    """The address that connected to our platform: the LAST forwarded entry. Earlier ones are caller-supplied."""
    hops = _forwarded_hops(request)
    if hops:
        return hops[-1]
    return request.client.host if request.client else "unknown"


def _is_trusted_proxy(ip: str) -> bool:
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return any(address in network for network in LOCAL_RANGES + CLOUDFLARE_RANGES)


def describe_client_ip(request: Request) -> str:
    """For logs, to confirm the proxy chain in production. Contains no addresses."""
    via = "cloudflare-or-private" if _is_trusted_proxy(_connecting_ip(request)) else "direct"
    return f"source={via} hops={len(_forwarded_hops(request))}"


def get_client_ip(request: Request) -> str:
    """Caller IP for rate limiting. Cloudflare's header is believed only when Cloudflare sent the request."""
    peer = _connecting_ip(request)
    cf_ip = (request.headers.get("cf-connecting-ip") or "").strip()
    if cf_ip and _is_trusted_proxy(peer):
        return cf_ip
    return peer


async def check_rate_limit(
    user_id: str,
    endpoint: str,
    limit: Optional[int] = None,
    window: Optional[int] = None,
):
    """
    Distributed Redis sliding window limiter.
    Raises HTTPException(429) when exceeded.
    """

    config = LIMITS.get(endpoint, LIMITS["default"])

    max_limit = limit if limit is not None else config["limit"]
    win_seconds = window if window is not None else config["window"]

    key = f"ratelimit:{user_id}:{endpoint}"

    try:
        current = redis_client.incr(key)

        if current == 1:
            redis_client.expire(key, win_seconds)

        ttl = redis_client.ttl(key)
        if ttl == -1:
            redis_client.expire(key, win_seconds)
            ttl = win_seconds

    except Exception:
        # Never block users if Redis goes down
        return

    print(
        f"[RATE LIMIT] "
        f"{endpoint} "
        f"user={user_id} "
        f"{current}/{max_limit} "
        f"ttl={ttl}"
    )

    if current > max_limit:
        retry_after = ttl if ttl > 0 else win_seconds
        raise HTTPException(
            status_code=429,
            detail=f"Rate limit exceeded. Try again in {retry_after} seconds.",
            headers={"Retry-After": str(retry_after)},
        )