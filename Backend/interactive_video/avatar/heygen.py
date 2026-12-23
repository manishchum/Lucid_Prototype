"""HeyGen Avatar 6 adapter for SCORM-only talking presenter segments."""
from __future__ import annotations

import os
import time
import uuid
from pathlib import Path
from typing import Any, Dict

import httpx

from interactive_video.avatar.base import render_avatar_overlay
from interactive_video.publisher import upload_file_sync

HEYGEN_API = "https://api.heygen.com"


def _key() -> str:
    value = (os.getenv("HEYGEN_API_KEY") or "").strip()
    if not value:
        raise RuntimeError("HEYGEN_API_KEY is not configured")
    return value


def _headers() -> Dict[str, str]:
    return {"x-api-key": _key(), "content-type": "application/json"}


def _public_upload(local_path: str, remote_path: str, content_type: str) -> str:
    return upload_file_sync(local_path, remote_path, content_type=content_type)


def _download(url: str, output_path: str) -> str:
    with httpx.stream("GET", url, timeout=180.0, follow_redirects=True) as response:
        response.raise_for_status()
        with open(output_path, "wb") as handle:
            for chunk in response.iter_bytes():
                handle.write(chunk)
    return output_path


def render_heygen_segment(
    base_video_path: str,
    audio_path: str,
    avatar_image_path: str,
    output_path: str,
    module_id: str,
    course_id: str,
    segment_id: str,
    language: str,
) -> str:
    """Generate a talking avatar and overlay it on the existing slide video.

    HeyGen requires publicly reachable media URLs. The existing public
    module-visuals bucket is reused for temporary source media, so no new
    storage service is introduced.
    """
    suffix = Path(audio_path).suffix.lower()
    audio_type = "audio/mpeg" if suffix == ".mp3" else "audio/wav"
    image_suffix = Path(avatar_image_path).suffix.lower() or ".png"
    image_type = "image/jpeg" if image_suffix in {".jpg", ".jpeg"} else "image/png"
    source_prefix = f"{module_id}/scorm/heygen-inputs/{course_id}_{segment_id}_{language}"
    image_url = _public_upload(avatar_image_path, f"{source_prefix}_avatar{image_suffix}", image_type)
    audio_url = _public_upload(audio_path, f"{source_prefix}_audio{suffix or '.wav'}", audio_type)

    payload: Dict[str, Any] = {
        "model": os.getenv("HEYGEN_AVATAR_MODEL", "heygen-avatar-6-turbo"),
        "audio": {"type": "url", "url": audio_url},
        "reference_images": [{"type": "url", "url": image_url}],
        "resolution": os.getenv("HEYGEN_AVATAR_RESOLUTION", "1080p"),
        "service_tier": os.getenv("HEYGEN_SERVICE_TIER", "default"),
        "motion_expressiveness": os.getenv("HEYGEN_MOTION_EXPRESSIVENESS", "default"),
    }
    response = httpx.post(
        f"{HEYGEN_API}/v3/models/avatars",
        headers={**_headers(), "Idempotency-Key": f"lucid-scorm-{course_id}-{segment_id}-{language}"},
        json=payload,
        timeout=120.0,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"HeyGen create avatar failed ({response.status_code}): {response.text[:1000]}")
    data = response.json().get("data") or {}
    video_id = data.get("video_id")
    if not video_id:
        raise RuntimeError(f"HeyGen returned no video_id: {response.text[:1000]}")

    timeout_seconds = int(os.getenv("HEYGEN_POLL_TIMEOUT_SECONDS", "1200"))
    poll_seconds = int(os.getenv("HEYGEN_POLL_INTERVAL_SECONDS", "10"))
    started = time.monotonic()
    while time.monotonic() - started < timeout_seconds:
        status_response = httpx.get(
            f"{HEYGEN_API}/v3/models/videos/{video_id}",
            headers={"x-api-key": _key()},
            timeout=60.0,
        )
        if status_response.status_code >= 400:
            raise RuntimeError(f"HeyGen status failed ({status_response.status_code}): {status_response.text[:1000]}")
        status_data = status_response.json().get("data") or {}
        status = str(status_data.get("status") or "").lower()
        if status == "completed":
            video_url = status_data.get("video_url")
            if not video_url:
                raise RuntimeError(f"HeyGen completed without video_url: {status_data}")
            avatar_video = f"{output_path}.heygen.mp4"
            _download(video_url, avatar_video)
            return render_avatar_overlay(base_video_path, output_path, avatar_video)
        if status in {"failed", "cancelled"}:
            raise RuntimeError(
                f"HeyGen video {video_id} {status}: "
                f"{status_data.get('failure_message') or status_data.get('error') or 'unknown error'}"
            )
        time.sleep(poll_seconds)
    raise TimeoutError(f"HeyGen video {video_id} did not complete within {timeout_seconds} seconds")
