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
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional, Protocol, Sequence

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
    caption_cues: Optional[Sequence[Any]] = None,
    layout: str = "overlay",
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

    logger.info("Rendering SCORM avatar using %s (layout=%s)", configured_asset, layout)

    is_image = Path(configured_asset).suffix.lower() in {".png", ".jpg", ".jpeg", ".webp"}
    avatar_input = ["-loop", "1", "-i", configured_asset] if is_image else ["-stream_loop", "-1", "-i", configured_asset]

    with tempfile.TemporaryDirectory(prefix="scorm_captions_") as caption_dir:
        subtitle_filter = _subtitle_filter(caption_cues, caption_dir)
        if layout == "side_by_side":
            # Use a compact 16:9 canvas with two stable sections. The slide is
            # kept intact on the left; the avatar never covers its image.
            video_filter = (
                "[0:v]scale=896:504[slide];"
                "color=c=0x0f172a:s=1280x720[canvas];"
                "[canvas][slide]overlay=0:(H-h)/2[stage];"
                "[1:v]scale=350:-2[avatar];"
                "[stage][avatar]overlay=930:(H-h)/2[composed]"
            )
        else:
            video_filter = "[1:v]scale=360:-1[avatar];[0:v][avatar]overlay=W-w-32:H-h-32[composed]"
        if subtitle_filter:
            video_filter += f";[composed]{subtitle_filter}[outv]"
        else:
            video_filter += ";[composed]null[outv]"

        cmd = [
            _FFMPEG, "-y", "-i", video_path,
            *avatar_input,
            "-filter_complex", video_filter,
            "-map", "[outv]", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "fast", "-crf", "22",
            "-c:a", "copy", "-shortest", output_path,
        ]
        result = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode("utf-8", errors="ignore")[-1600:])
        return output_path


def _cue_value(cue: Any, name: str, default: Any = None) -> Any:
    if isinstance(cue, dict):
        return cue.get(name, default)
    return getattr(cue, name, default)


def _srt_timestamp(seconds: float) -> str:
    value = max(0, int(float(seconds) * 1000))
    duration = timedelta(milliseconds=value)
    total_seconds = int(duration.total_seconds())
    milliseconds = value % 1000
    hours, remainder = divmod(total_seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{milliseconds:03d}"


def _subtitle_filter(caption_cues: Optional[Sequence[Any]], caption_dir: str) -> str:
    if (os.getenv("SCORM_CAPTIONS", "on") or "on").strip().lower() in {"0", "false", "off", "no"}:
        return ""
    cues = list(caption_cues or [])
    if not cues:
        return ""
    srt_path = Path(caption_dir) / "captions.srt"
    blocks = []
    for index, cue in enumerate(cues, start=1):
        text = str(_cue_value(cue, "text", "") or "").strip()
        if not text:
            continue
        start = float(_cue_value(cue, "start", 0) or 0)
        end = float(_cue_value(cue, "end", start + 2) or (start + 2))
        blocks.append(f"{index}\n{_srt_timestamp(start)} --> {_srt_timestamp(max(end, start + 0.1))}\n{text}\n")
    if not blocks:
        return ""
    srt_path.write_text("\n".join(blocks), encoding="utf-8")
    escaped = srt_path.as_posix().replace(":", r"\:").replace("'", r"\'")
    font_size = os.getenv("SCORM_CAPTION_FONT_SIZE", "14")
    margin = os.getenv("SCORM_CAPTION_MARGIN", "22")
    return f"subtitles='{escaped}':force_style='FontName=Arial,FontSize={font_size},PrimaryColour=&H00FFFFFF,OutlineColour=&H0010182B,Outline=2,Shadow=1,Alignment=2,MarginV={margin}'"
