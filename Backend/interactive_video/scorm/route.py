"""SCORM package generation and retrieval endpoints."""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel

from utils.auth import RequestAuth, get_request_auth_required
from utils.supabase_client import supabase_admin
from utils.redis_client import redis_client
from .pipeline import run_scorm_pipeline

router = APIRouter(prefix="/api/scorm-video", tags=["scorm-video"])
ACTIVE = ["pending", "parsing_document", "planning_course", "rendering_slides", "synthesizing_voice", "composing_video", "rendering_avatar", "building_package", "publishing_package"]


class StartScormRequest(BaseModel):
    processed_module_id: str
    force_regenerate: bool = False
    avatar_mode: str = "simli_avatar"


def _module_company(module_id: str):
    module = supabase_admin.table("processed_modules").select("processed_module_id, original_module_id").eq("processed_module_id", module_id).maybe_single().execute()
    if not module.data:
        return None, None
    training = supabase_admin.table("training_modules").select("company_id, uploaded_by").eq("module_id", module.data["original_module_id"]).maybe_single().execute()
    return module.data, training.data


def _assert_module_access(module_id: str, auth_ctx: RequestAuth):
    module, training = _module_company(module_id)
    if not module or not training:
        raise HTTPException(status_code=404, detail="Processed module not found")
    if auth_ctx.company_id and str(auth_ctx.company_id) != str(training["company_id"]):
        raise HTTPException(status_code=403, detail="Company access denied")
    return module, training


@router.post("/start")
async def start_scorm_job(
    request: StartScormRequest,
    background_tasks: BackgroundTasks,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
):
    module, training = _module_company(request.processed_module_id)
    if not module or not training:
        raise HTTPException(status_code=404, detail="Processed module not found")
    if auth_ctx.company_id and str(auth_ctx.company_id) != str(training["company_id"]):
        raise HTTPException(status_code=403, detail="Company access denied")
    company = supabase_admin.table("companies").select("subscription_addons").eq("company_id", training["company_id"]).maybe_single().execute()
    addons = company.data.get("subscription_addons", []) if company.data else []
    if "lucid_studio_video_scorm" not in addons:
        raise HTTPException(status_code=403, detail="SCORM video is not enabled for this company")

    if not request.force_regenerate:
        existing = supabase_admin.table("scorm_video_jobs").select("id, status").eq("processed_module_id", request.processed_module_id).in_("status", ACTIVE).limit(1).execute()
        if existing.data:
            return {"job_id": existing.data[0]["id"], "status": existing.data[0]["status"], "message": "Job already in progress"}
    lock_key = f"scorm_video:lock:{request.processed_module_id}"
    try:
        if not redis_client.set(lock_key, "1", nx=True, ex=1800):
            raise HTTPException(status_code=409, detail="SCORM generation is already locked for this module")
    except HTTPException:
        raise
    except Exception:
        # Redis is a coordination aid; the database job check remains the source
        # of truth if Redis is temporarily unavailable.
        pass
    job = supabase_admin.table("scorm_video_jobs").insert({
        "processed_module_id": request.processed_module_id,
        "status": "pending",
        "avatar_mode": request.avatar_mode,
    }).execute()
    if not job.data:
        try:
            redis_client.delete(lock_key)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail="Failed to create SCORM job")
    job_id = job.data[0]["id"]
    background_tasks.add_task(run_scorm_pipeline, job_id, request.processed_module_id, request.avatar_mode)
    return {"job_id": job_id, "status": "pending"}


@router.get("/status/{job_id}")
async def scorm_job_status(job_id: str, auth_ctx: RequestAuth = Depends(get_request_auth_required)):
    result = supabase_admin.table("scorm_video_jobs").select("*").eq("id", job_id).maybe_single().execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="SCORM job not found")
    _assert_module_access(result.data["processed_module_id"], auth_ctx)
    return result.data


@router.get("/package/{module_id}")
async def get_scorm_package(module_id: str, auth_ctx: RequestAuth = Depends(get_request_auth_required)):
    _assert_module_access(module_id, auth_ctx)
    result = supabase_admin.table("scorm_video_packages").select("*").eq("processed_module_id", module_id).order("package_version", desc=True).limit(1).maybe_single().execute()
    if not result.data:
        raise HTTPException(status_code=404, detail="SCORM package not found")
    return result.data
