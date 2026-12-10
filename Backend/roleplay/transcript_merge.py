"""
Rules for combining the transcript the SERVER recorded with messages a CLIENT sends.

Server-recorded turns (realtime pipelines) are authoritative. Client messages are unverified: they are
sanitized, tagged ``source: "client"``, can never rewrite or remove stored turns, and when the server
already holds recorded turns they can only ADD learner (user) lines, never lines attributed to the
avatar. Older clients that never had a server recording (legacy PUT flow) keep working: their own
transcript is accepted as before, only tagged and bounded.
"""
from typing import Any, Dict, List

_USER_ROLES = {"user", "learner", "human"}
_AI_ROLES = {"avatar", "bot", "assistant", "ai", "model", "bot_chunk"}
MAX_CLIENT_MESSAGES = 1000
MAX_TEXT_CHARS = 4000
_KEPT_KEYS = ("role", "sender", "timestamp", "id")


def role_kind(message: Dict[str, Any]) -> str:
    """'user', 'ai' or '' (unknown) from either a ``role`` or ``sender`` key."""
    r = str(message.get("role") or message.get("sender") or "").strip().lower()
    if r in _USER_ROLES:
        return "user"
    if r in _AI_ROLES:
        return "ai"
    return ""


def sanitize_client_messages(raw: Any) -> List[Dict[str, Any]]:
    """Whitelist keys, bound size and tag as client-sourced. Unknown roles and empty text are dropped."""
    if not isinstance(raw, list):
        return []
    out: List[Dict[str, Any]] = []
    for item in raw[-MAX_CLIENT_MESSAGES:]:
        if not isinstance(item, dict) or not role_kind(item):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        clean: Dict[str, Any] = {k: item[k] for k in _KEPT_KEYS if k in item and isinstance(item[k], (str, int, float))}
        clean["text"] = text[:MAX_TEXT_CHARS]
        clean["source"] = "client"
        out.append(clean)
    return out


def has_server_recorded_turns(stored: List[Dict[str, Any]]) -> bool:
    return any(isinstance(m, dict) and m.get("source") != "client" for m in stored)


def merge_client_messages(stored: Any, client_raw: Any) -> List[Dict[str, Any]]:
    """Return the transcript to keep: ``stored`` first, client additions per the rules above."""
    stored_list = [m for m in stored if isinstance(m, dict)] if isinstance(stored, list) else []
    client = sanitize_client_messages(client_raw)
    if not client:
        return stored_list
    if not has_server_recorded_turns(stored_list):
        # Legacy client-owned transcript: accept the client's full list, but never shrink what is stored.
        return client if len(client) >= len(stored_list) else stored_list
    seen = {str(m.get("text") or "").strip().lower() for m in stored_list}
    merged = list(stored_list)
    for m in client:
        key = m["text"].strip().lower()
        if role_kind(m) != "user" or key in seen:
            continue  # the client cannot add avatar lines to a server-recorded call
        merged.append(m)
        seen.add(key)
    return merged
