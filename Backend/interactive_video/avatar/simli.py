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

from interactive_video.avatar.base import render_avatar_overlay
from interactive_video.composer import _FFMPEG


def _key() -> str:
    value = (os.getenv("SIMLI_API_KEY") or "").strip()
    if not value:
        raise RuntimeError("SIMLI_API_KEY is not configured")
    return value


def _face_id() -> str:
    value = (os.getenv("SIMLI_FACE_ID") or "").strip()
    if not value:
        raise RuntimeError(
            "SIMLI_FACE_ID is not configured. Create/select a Simli face and "
            "add its faceId to Backend/.env."
        )
    return value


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

        config = SimliConfig(
            faceId=_face_id(),
            maxSessionLength=int(os.getenv("SIMLI_MAX_SESSION_LENGTH", "600")),
            maxIdleTime=int(os.getenv("SIMLI_MAX_IDLE_TIME", "30")),
            audioInputFormat="pcm16",
        )
        async with SimliClient(api_key=_key(), config=config) as connection:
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
