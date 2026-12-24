"""Simli renderer for SCORM-only talking avatar segments.

Simli provides a realtime lip-synced stream. The stream is captured and muxed
to MP4 locally, after which the existing slide video is used as the
background. HeyGen remains available in heygen.py but is not called by the
SCORM pipeline.
"""
from __future__ import annotations

import asyncio
import fractions
import os
import subprocess
import tempfile
from pathlib import Path

from ai.cost_calculator import CostCalculator
from ai.model_manager import ModelManager
from ai.types import UsageLog
from ai.usage_tracker import UsageTracker
from interactive_video.avatar.base import render_avatar_overlay
from interactive_video.composer import _FFMPEG
from utils.db.ai_db import supabase

AVATAR_FEATURE = "scorm_avatar_generation"


def _provider_config():
    model_config = ModelManager.get(AVATAR_FEATURE, use_cache=False)
    provider = str(model_config.provider or "").strip().lower()
    if provider != "simli":
        raise RuntimeError(f"Unsupported SCORM avatar provider configured in DB: {provider}")

    provider_row = (
        supabase.table("ai_provider_config")
        .select("api_env_name, settings")
        .eq("provider_name", provider)
        .maybe_single()
        .execute()
    ).data or {}
    settings = provider_row.get("settings") or {}
    api_env_name = provider_row.get("api_env_name") or "SIMLI_API_KEY"
    api_key = (os.getenv(api_env_name) or "").strip()
    face_id = str(settings.get("face_id") or "").strip()
    if not api_key:
        raise RuntimeError(f"{api_env_name} is not configured")
    if not face_id:
        raise RuntimeError("Simli face_id is not configured in ai_provider_config.settings")
    return model_config, api_key, face_id


def _pcm16k_mono(audio_path: str, output_path: str) -> str:
    result = subprocess.run(
        [
            _FFMPEG, "-y", "-i", audio_path,
            "-ar", "16000", "-ac", "1", "-f", "s16le", output_path,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", errors="ignore")[-1200:])
    return output_path


async def _render_simli(audio_path: str, output_path: str) -> str:
    try:
        from simli import SimliClient, SimliConfig
        from simli.simli import SimliModels
        import av
    except ImportError as exc:
        raise RuntimeError(
            "Simli support requires the 'simli-ai' package. "
            "Install Backend/requirements.txt first."
        ) from exc

    with tempfile.TemporaryDirectory(prefix="simli_audio_") as work_dir:
        raw_audio = _pcm16k_mono(audio_path, str(Path(work_dir) / "audio.raw"))
        with open(raw_audio, "rb") as handle:
            audio = handle.read()

        model_config, api_key, face_id = _provider_config()
        try:
            simli_model = SimliModels(str(model_config.model).lower())
        except ValueError as exc:
            raise RuntimeError(f"Unsupported Simli model configured in DB: {model_config.model}") from exc
        config = SimliConfig(
            faceId=face_id,
            maxSessionLength=int(os.getenv("SIMLI_MAX_SESSION_LENGTH", "600")),
            maxIdleTime=int(os.getenv("SIMLI_MAX_IDLE_TIME", "30")),
            audioInputFormat="pcm16",
            model=simli_model,
        )
        async with SimliClient(api_key=api_key, config=config) as connection:
            video_task = asyncio.create_task(_collect_video_frames(connection))
            audio_task = asyncio.create_task(_collect_audio_frames(connection))
            await connection.send(audio)
            video_frames, audio_frames = await asyncio.gather(video_task, audio_task)
            if not video_frames:
                raise RuntimeError("Simli returned no avatar video frames")
            _write_simli_mp4(av, video_frames, audio_frames, output_path)
    return output_path


async def _collect_video_frames(connection):
    frames = []
    async for frame in connection.getVideoStreamIterator("rgb24"):
        if frame is None:
            break
        frames.append(frame)
    return frames


async def _collect_audio_frames(connection):
    frames = []
    async for frame in connection.getAudioStreamIterator():
        if frame is None:
            break
        frames.append(frame)
    return frames


def _write_simli_mp4(av, video_frames, audio_frames, output_path: str) -> None:
    """Encode after dimensions are known, avoiding Simli FileRenderer's
    PyAV width-after-open error on current PyAV releases.
    """
    first = video_frames[0]
    container = av.open(output_path, "w", format="mp4")
    try:
        video_stream = container.add_stream("h264", rate=25)
        video_stream.width = first.width
        video_stream.height = first.height
        video_stream.pix_fmt = "yuv420p"
        video_stream.codec_context.time_base = fractions.Fraction(1, 25)

        audio_stream = None
        if audio_frames:
            sample_rate = int(audio_frames[0].sample_rate or 48000)
            audio_stream = container.add_stream("aac", rate=sample_rate)

        for index, frame in enumerate(video_frames):
            frame.pts = index
            frame.time_base = fractions.Fraction(1, 25)
            for packet in video_stream.encode(frame):
                container.mux(packet)
        for packet in video_stream.encode():
            container.mux(packet)

        if audio_stream:
            for frame in audio_frames:
                for packet in audio_stream.encode(frame):
                    container.mux(packet)
            for packet in audio_stream.encode():
                container.mux(packet)
    finally:
        container.close()


def render_simli_segment(
    base_video_path: str,
    audio_path: str,
    output_path: str,
    caption_cues=None,
) -> str:
    """Render a Simli talking avatar and overlay it on the slide video."""
    avatar_video = f"{output_path}.simli.mp4"
    asyncio.run(_render_simli(audio_path, avatar_video))
    return render_avatar_overlay(
        base_video_path,
        output_path,
        avatar_video,
        caption_cues=caption_cues,
        layout="side_by_side",
    )


def log_simli_usage(
    company_id: str,
    user_id: str | None,
    duration_seconds: float,
    language: str,
) -> None:
    """Record Simli minutes using DB-configured unit pricing."""
    try:
        model_config = ModelManager.get(AVATAR_FEATURE, use_cache=False)
        minutes = max(float(duration_seconds), 0.0) / 60.0
        cost_usd = minutes * float(model_config.unit_cost_usd or 0.0)
        cost_inr = cost_usd * float(CostCalculator.get_usd_to_inr_rate())
        UsageTracker.log(UsageLog(
            company_id=str(company_id),
            user_id=str(user_id or "system"),
            feature_id=model_config.feature_id,
            provider=model_config.provider,
            model=model_config.model,
            route="/api/scorm-video",
            prompt_version=1,
            input_tokens=0,
            output_tokens=0,
            total_tokens=0,
            cost_usd=round(cost_usd, 8),
            cost_inr=round(cost_inr, 6),
            latency_ms=0,
            status="success",
            usage_quantity=minutes,
            usage_unit=model_config.usage_unit or "minutes",
            duration_seconds=float(duration_seconds),
        ))
    except Exception:
        # Usage logging must not destroy a successfully rendered SCORM asset.
        import logging
        logging.getLogger("interactive_video.avatar.simli").exception(
            "Could not record Simli usage for %s/%s", company_id, language
        )
