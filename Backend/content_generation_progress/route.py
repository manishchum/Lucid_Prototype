import os
from fastapi import APIRouter, Request, Depends
from utils.auth import RequestAuth, get_request_auth_gradual, assert_module_access_if_known
from fastapi.responses import JSONResponse
from utils.auth_bridge import get_service_supabase_client


router = APIRouter()

# # Supabase init (same behavior as "@/lib/supabase")
# supabaseUrl = os.getenv("NEXT_PUBLIC_SUPABASE_URL") or os.getenv("SUPABASE_URL") or ""
# supabaseKey = (
#     os.getenv("NEXT_PUBLIC_SUPABASE_ANON_KEY")
#     or os.getenv("SUPABASE_ANON_KEY")
#     or os.getenv("SUPABASE_SERVICE_ROLE_KEY")
#     or ""
# )
# supabase: Client = create_client(supabaseUrl, supabaseKey)


@router.get("/processing-status")
async def GET(req: Request, auth_ctx: RequestAuth = Depends(get_request_auth_gradual)):
    module_id = req.query_params.get("module_id")
    if not module_id:
        return JSONResponse(content={"error": "Missing module_id"}, status_code=400)
    await assert_module_access_if_known(auth_ctx, module_id=module_id)

    db = get_service_supabase_client()

    # Get processed_modules progress
    pmRes = (
        db
        .table("processed_modules")
        .select("content")
        .eq("original_module_id", module_id)
        .execute()
    )

    rows = getattr(pmRes, "data", None)
    error = getattr(pmRes, "error", None)

    if error:
        msg = error.get("message") if isinstance(error, dict) else str(error)
        return JSONResponse(content={"error": msg}, status_code=500)

    total = len(rows) if isinstance(rows, list) else 0
    completed = (
        len([r for r in rows if isinstance(r, dict) and r.get("content") and str(r.get("content")).strip() != ""])
        if isinstance(rows, list)
        else 0
    )
    percent = round((completed / total) * 100) if total else 0

    # Get job status from content_jobs
    jobStatus = None
    jobsRes = (
        db
        .table("content_jobs")
        .select("status")
        .eq("module_id", module_id)
        .order("created_at", desc=True)
        .limit(1)
        .execute()
    )

    jobs = getattr(jobsRes, "data", None)
    jobError = getattr(jobsRes, "error", None)

    if (not jobError) and jobs and isinstance(jobs, list) and len(jobs) > 0:
        jobStatus = jobs[0].get("status")

    return JSONResponse(content={"total": total, "completed": completed, "percent": percent, "jobStatus": jobStatus})
