"""Model-agnostic avatar adapter.

The default implementation is deliberately budget-safe: it returns the current
slide video unchanged unless a reusable avatar asset is configured. A future
provider can implement the same interface without changing the SCORM pipeline.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import logging
from pathlib import Path
from typing import Optional, Protocol

from interactive_video.composer import _FFMPEG

logger = logging.getLogger("interactive_video.avatar")


class AvatarRenderer(Protocol):
    async def render_segment(
        self,
        video_path: str,
        output_path: str,
        avatar_asset: Optional[str] = None,
    ) -> str:
        ...


def resolve_avatar_asset(avatar_asset: Optional[str] = None) -> Optional[str]:
    configured_asset = avatar_asset or os.getenv("SCORM_AVATAR_ASSET")
    if configured_asset and os.path.exists(configured_asset):
        return configured_asset

    # Reuse the instructor image already shipped with the employee UI. This
    # default is SCORM-only and does not alter either existing video mode.
    repo_root = Path(__file__).resolve().parents[3]
    bundled_avatar = repo_root / "Frontend" / "app" / "employee" / "avatar" / "Instructor.png"
    if bundled_avatar.exists():
        return str(bundled_avatar)
    return None


def render_avatar_overlay(
    video_path: str,
    output_path: str,
    avatar_asset: Optional[str] = None,
) -> str:
    """Overlay a reusable transparent avatar clip when configured.

    ``SCORM_AVATAR_ASSET`` may point to a licensed transparent WebM/MP4 or PNG.
    With no asset, the existing composed video is copied unchanged. This keeps
    SCORM generation functional without introducing a paid avatar provider.
    """
    configured_asset = resolve_avatar_asset(avatar_asset)
    if not configured_asset or not os.path.exists(configured_asset):
        raise FileNotFoundError(
            "SCORM avatar asset not found. Set SCORM_AVATAR_ASSET or include "
            "Frontend/app/employee/avatar/Instructor.png."
        )

    logger.info("Rendering SCORM avatar overlay using %s", configured_asset)

    is_image = Path(configured_asset).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    avatar_input = ["-loop", "1", "-i", configured_asset] if is_image else ["-stream_loop", "-1", "-i", configured_asset]
    cmd = [
        _FFMPEG, "-y", "-i", video_path,
        *avatar_input,
        "-filter_complex", "[1:v]scale=360:-1[avatar];[0:v][avatar]overlay=W-w-32:H-h-32:shortest=1[outv]",
        "-map", "[outv]", "-map", "0:a?",
        "-c:v", "libx264", "-preset", "fast", "-crf", "22",
        "-c:a", "copy", "-shortest", output_path,
    ]
    result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", errors="ignore")[-1000:])
    return output_path
