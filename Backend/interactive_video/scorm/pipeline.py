"""SCORM-specific orchestration built on the existing interactive-video stages."""
from __future__ import annotations

import datetime
import logging
import os
import shutil
import tempfile
import traceback

from fastapi.concurrency import run_in_threadpool

from interactive_video.avatar import render_avatar_overlay, resolve_avatar_asset
# HeyGen is intentionally retained for a future paid-provider switch, but is
# disabled while the project uses Simli credits.
# from interactive_video.avatar.heygen import render_heygen_segment
from interactive_video.avatar.simli import log_simli_usage, render_simli_segment
from interactive_video.document_parser import parse_document_context
from interactive_video.planner import generate_course_manifest
from interactive_video.slide_renderer import render_course_slides_async
from interactive_video.voice_generator import synthesize_course_audio
from interactive_video.composer import compose_course_videos, concat_videos_sync
from interactive_video.publisher import ensure_bucket_exists_sync, upload_file_sync
from interactive_video.models import CourseManifest
from interactive_video.scorm.package_builder import build_scorm_package
from utils.supabase_client import supabase_admin
from utils.redis_client import redis_client

logger = logging.getLogger("interactive_video.scorm.pipeline")

STAGES = {
    "parsing_document": 1,
    "planning_course": 2,
    "rendering_slides": 3,
    "synthesizing_voice": 4,
    "composing_video": 5,
    "rendering_avatar": 6,
    "building_package": 7,
    "publishing_package": 8,
}


def _update_job(job_id: str, status: str, progress: int, error: str | None = None) -> None:
    supabase_admin.table("scorm_video_jobs").update({
        "status": status,
        "progress": progress,
        "current_stage": status,
        "error": error,
        "updated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    }).eq("id", job_id).execute()


def _upload_package(path: str, module_id: str, course_id: str) -> str:
    bucket = "module-visuals"
    storage_path = f"{module_id}/scorm/{course_id}.scorm.zip"
    with open(path, "rb") as handle:
        supabase_admin.storage.from_(bucket).upload(
            path=storage_path,
            file=handle.read(),
            file_options={"content-type": "application/zip", "upsert": "true"},
        )
    value = supabase_admin.storage.from_(bucket).get_public_url(storage_path)
    if isinstance(value, dict):
        return value.get("publicURL") or value.get("publicUrl") or ""
    return str(value)


async def run_scorm_pipeline(
    job_id: str,
    processed_module_id: str,
    avatar_mode: str = "simli_avatar",
    segment_limit: int | None = None,
) -> bool:
    tmp_dir = tempfile.mkdtemp(prefix=f"scorm_video_{job_id}_")
    try:
        _update_job(job_id, "parsing_document", 5)
        context = await parse_document_context(processed_module_id)

        _update_job(job_id, "planning_course", 15)
        manifest = await generate_course_manifest(context)
        if segment_limit and segment_limit > 0:
            manifest.segments = manifest.segments[:segment_limit]
            manifest.total_segments = len(manifest.segments)
            manifest.quiz_gates = sum(1 for item in manifest.segments if item.type == "quiz_gate")
            logger.info("SCORM development limit enabled: rendering %s segment(s)", manifest.total_segments)
        manifest.avatar_mode = avatar_mode
        manifest.scorm_version = "1.2"

        _update_job(job_id, "rendering_slides", 30)
        manifest = await render_course_slides_async(manifest, context, output_dir=os.path.join(tmp_dir, "slides"), enable_usage_logging=True)
        _update_job(job_id, "synthesizing_voice", 45)
        manifest = await synthesize_course_audio(
            manifest,
            context,
            output_dir=os.path.join(tmp_dir, "audio"),
            enable_usage_logging=True,
            include_all_languages=True,
        )
        _update_job(job_id, "composing_video", 60)
        manifest = await compose_course_videos(
            manifest,
            output_dir=os.path.join(tmp_dir, "video"),
            include_all_languages=True,
        )

        _update_job(job_id, "rendering_avatar", 70)
        if avatar_mode == "heygen_avatar":
            # HeyGen code is preserved in avatar/heygen.py but disabled.
            # Fall through to the active Simli renderer for existing jobs that
            # were created before the provider switch.
            logger.warning("HeyGen avatar mode is disabled; using Simli instead")
            avatar_mode = "simli_avatar"
        if avatar_mode == "simli_avatar":
            for segment in manifest.segments:
                for language, base_video in list((segment.video_paths or {}).items()):
                    audio_path = (segment.audio_paths or {}).get(language)
                    if not base_video or not audio_path or not os.path.exists(base_video) or not os.path.exists(audio_path):
                        continue
                    output = os.path.join(tmp_dir, "video", f"{segment.id}_simli_{language}.mp4")
                    cues = (segment.subtitle_cues_by_language or {}).get(language, [])
                    await run_in_threadpool(render_simli_segment, base_video, audio_path, output, cues)
                    await run_in_threadpool(
                        log_simli_usage,
                        context.company_id,
                        context.uploaded_by,
                        (segment.duration_by_language or {}).get(language, segment.duration),
                        language,
                    )
                    segment.video_paths[language] = output
                    if language == "en":
                        segment.video_en_path = output
                    elif language == "hi":
                        segment.video_hi_path = output
        elif avatar_mode != "none":
            avatar_asset = resolve_avatar_asset()
            if not avatar_asset:
                raise FileNotFoundError(
                    "SCORM avatar is required but was not found. Set SCORM_AVATAR_ASSET "
                    "or include Frontend/app/employee/avatar/Instructor.png."
                )
            for segment in manifest.segments:
                for language, base_video in list((segment.video_paths or {}).items()):
                    if not base_video or not os.path.exists(base_video):
                        continue
                    output = os.path.join(tmp_dir, "video", f"{segment.id}_avatar_{language}.mp4")
                    render_avatar_overlay(base_video, output, avatar_asset)
                    segment.video_paths[language] = output
                    if language == "en":
                        segment.video_en_path = output
                    elif language == "hi":
                        segment.video_hi_path = output

        # Build and publish language-specific avatar videos. Only EN and HI
        # update legacy processed_modules columns; other languages remain in
        # the SCORM manifest/assets until dedicated columns are introduced.
        language_segments: dict[str, list[str]] = {}
        for segment in manifest.segments:
            for language, video_path in (segment.video_paths or {}).items():
                if video_path and os.path.exists(video_path):
                    language_segments.setdefault(language, []).append(video_path)
        manifest.final_video_paths = {}
        language_urls: dict[str, str] = {}
        for language, paths in language_segments.items():
            final_path = os.path.join(tmp_dir, "video", f"final_{language}.mp4")
            await run_in_threadpool(concat_videos_sync, paths, final_path)
            manifest.final_video_paths[language] = final_path
            if language == "en":
                manifest.final_video_en_path = final_path
            elif language == "hi":
                manifest.final_video_hi_path = final_path

        _update_job(job_id, "building_package", 82)
        package_path = await run_in_threadpool(build_scorm_package, manifest, tmp_dir)
        _update_job(job_id, "publishing_package", 92)
        await run_in_threadpool(ensure_bucket_exists_sync)
        package_url = await run_in_threadpool(_upload_package, package_path, processed_module_id, manifest.course_id)
        for language, final_path in manifest.final_video_paths.items():
            language_urls[language] = await run_in_threadpool(
                upload_file_sync,
                final_path,
                f"{processed_module_id}/scorm/{manifest.course_id}_{language}.mp4",
            )
        manifest.video_url = language_urls.get("en")
        manifest.video_url_hinglish = language_urls.get("hi")
        manifest.scorm_package_path = package_path
        manifest.scorm_package_url = package_url

        now = datetime.datetime.now(datetime.timezone.utc).isoformat()
        latest = supabase_admin.table("scorm_video_packages").select("package_version").eq("processed_module_id", processed_module_id).order("package_version", desc=True).limit(1).execute()
        package_version = ((latest.data or [{}])[0].get("package_version") or 0) + 1
        package_row = supabase_admin.table("scorm_video_packages").insert({
            "processed_module_id": processed_module_id,
            "package_version": package_version,
            "scorm_version": "1.2",
            "package_url": package_url,
            "manifest": manifest.model_dump(mode="json"),
            "avatar_mode": avatar_mode,
            "status": "completed",
            "generated_at": now,
            "updated_at": now,
        }).execute()
        package_id = package_row.data[0].get("id") if package_row.data else None
        module_update = {
            "scorm_status": "completed",
            "scorm_package_url": package_url,
            "scorm_generated_at": now,
        }
        if language_urls.get("en"):
            module_update.update({"video_url": language_urls["en"], "video_status": "completed", "video_generated_at": now})
        if language_urls.get("hi"):
            module_update["video_url_hinglish"] = language_urls["hi"]
        if package_id:
            module_update["scorm_package_id"] = package_id
        supabase_admin.table("processed_modules").update(module_update).eq("processed_module_id", processed_module_id).execute()
        supabase_admin.table("scorm_video_jobs").update({
            "status": "completed", "progress": 100, "current_stage": "completed",
            "job_metadata": {
                "package_url": package_url,
                "course_id": manifest.course_id,
                "language_video_urls": language_urls,
            },
            "updated_at": now,
        }).eq("id", job_id).execute()
        return True
    except Exception as exc:
        logger.error("SCORM job %s failed:\n%s", job_id, traceback.format_exc())
        try:
            _update_job(job_id, "failed", 0, str(exc))
        except Exception:
            logger.exception("Could not update failed SCORM job %s", job_id)
        return False
    finally:
        try:
            redis_client.delete(f"scorm_video:lock:{processed_module_id}")
        except Exception:
            pass
        shutil.rmtree(tmp_dir, ignore_errors=True)
