"""User-uploaded profile photos.

Photos live in the public Supabase Storage bucket `avatars` as <user_id>/<random>.<ext>;
users.avatar_url stores the public URL. NULL means "no photo" (the UI shows a silhouette).
"""
import logging
import uuid
from typing import Optional, Tuple

from utils.supabase_client import get_supabase_admin

logger = logging.getLogger(__name__)

BUCKET = "avatars"
MAX_AVATAR_BYTES = 2 * 1024 * 1024  # 2 MB


def sniff_image_type(data: bytes) -> Optional[Tuple[str, str]]:
    """(content_type, extension) from the file's magic bytes; None unless JPEG/PNG/WebP."""
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg", "jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png", "png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def _ensure_bucket(client) -> None:
    try:
        client.storage.get_bucket(BUCKET)
    except Exception:
        try:
            client.storage.create_bucket(
                BUCKET,
                options={
                    "public": True,
                    "file_size_limit": MAX_AVATAR_BYTES,
                    "allowed_mime_types": ["image/jpeg", "image/png", "image/webp"],
                },
            )
        except Exception as exc:  # another worker may have created it meanwhile
            logger.warning("avatars bucket create: %s", exc)


def _public_url(client, path: str) -> str:
    url = client.storage.from_(BUCKET).get_public_url(path)
    if isinstance(url, dict):
        url = url.get("publicURL") or url.get("publicUrl") or ""
    return str(url).rstrip("?")


def _path_from_url(url: Optional[str]) -> Optional[str]:
    marker = f"/{BUCKET}/"
    if not url or marker not in url:
        return None
    return url.split(marker, 1)[1].split("?", 1)[0] or None


def upload_avatar(user_id: str, data: bytes, content_type: str, ext: str) -> str:
    """Store the photo and return its public URL (blocking; call from a threadpool)."""
    client = get_supabase_admin()
    _ensure_bucket(client)
    path = f"{user_id}/{uuid.uuid4().hex}.{ext}"
    client.storage.from_(BUCKET).upload(
        path=path, file=data, file_options={"content-type": content_type, "cache-control": "31536000"}
    )
    return _public_url(client, path)


def delete_avatar_file(url: Optional[str]) -> None:
    """Best-effort removal of the file behind an old avatar URL."""
    path = _path_from_url(url)
    if not path:
        return
    try:
        get_supabase_admin().storage.from_(BUCKET).remove([path])
    except Exception as exc:
        logger.warning("could not delete old avatar %s: %s", path, exc)
