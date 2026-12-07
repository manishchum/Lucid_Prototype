"""Preset profile avatars.

The avatar files live in Frontend/public/avatars as mc-<n>.svg. The list is generated into
Backend/data/avatar_manifest.json by `npm run avatars:build` (run from Frontend/).
users.avatar_url stores the public path, e.g. "/avatars/mc-3.svg".
"""
import json
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

MANIFEST_PATH = Path(__file__).resolve().parents[1] / "data" / "avatar_manifest.json"
_AVATAR_RE = re.compile(r"/avatars/mc-\d{1,3}\.svg")


@lru_cache(maxsize=1)
def available_avatar_urls() -> List[str]:
    """Avatar paths from the manifest ([] if the manifest is missing or empty)."""
    try:
        data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        return [f"/avatars/{a}.svg" for a in data.get("avatars", []) if isinstance(a, str)]
    except Exception:
        return []


def is_valid_avatar_url(value: Any) -> bool:
    """True only for a bundled preset: right shape, and listed in the manifest when one exists."""
    if not isinstance(value, str) or not _AVATAR_RE.fullmatch(value):
        return False
    available = available_avatar_urls()
    return not available or value in available


def random_avatar_url() -> Optional[str]:
    available = available_avatar_urls()
    return random.choice(available) if available else None


def ensure_avatar(user_data: Dict[str, Any]) -> None:
    """Give a new user a random preset avatar unless one was supplied. No-op without avatars."""
    if user_data.get("avatar_url"):
        return
    chosen = random_avatar_url()
    if chosen:
        user_data["avatar_url"] = chosen
