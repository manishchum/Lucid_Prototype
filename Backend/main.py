import asyncio
import sys
import os
import logging
import re

os.environ["OTEL_SDK_DISABLED"] = "true"
os.environ["GUARDRAILS_DISABLE_TRACING"] = "true"
logging.getLogger("opentelemetry").setLevel(logging.CRITICAL)

# Build version: 2026.09.27-cloudbuild-02
if sys.platform.startswith("win"):
    asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

# Import FastAPI and middleware Routes
from fastapi import FastAPI, Request, Depends
from utils.auth import require_cron_caller
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from fastapi.exceptions import HTTPException
from config import FRONTEND_URL, CORS_ALLOWED_DOMAINS
from utils.cors import build_cors_origin_regex, is_cors_origin_allowed
from utils.exceptions import ApiException
from utils.logging import ErrorLogger
from utils.supabase_client import (
    UnauthenticatedDatabaseAccessError,
    clear_current_user_context,
    set_current_user_context,
    set_current_request_info,
)
from openai_upload.route import router as openai_upload_router
from start_content_generation.route import router as start_content_generation_router
from learning_style.route import router as learning_style_router
from gpt_mcq_quiz.route import router as gpt_mcq_quiz_router
from gpt_feedback.route import router as gpt_feedback_router
from submit_assessment.route import router as submit_assessment_router
from training_plan.route import router as training_plan_router
from content_generation_progress.route import router as content_generation_progress_router
from tts.route import router as tts_router
from gpt_video_generation.route import router as gpt_video_generation_router
from generate_infographic.route import router as generate_infographic_router
from flashcard_generation.route import router as flashcard_generation_router
from generate_mindmap.route import router as generate_mindmap_router
from gamification.route import router as gamification_router
from module_chat.route import router as module_chat
# from assistant.route import router as assistant_router
# from assistant.chat.route import router as assistant_chat_router
from change_password.route import router as change_password_router
from task_manager.route import router as task_manager_router
from stt.route import router as stt_router
from routes import users, roles, assessments, companies, content_jobs, learning_plan, learning_style, training_modules, dispatch, processed_modules, module_progress, content_generation_history, employee_assessment, notifications, employees, reports, content_library, auth, unsubscribe
from routes.analytics_export import router as analytics_export_router
from routes.career_journeys import router as career_journeys_router
from routes.employee_dashboard import router as employee_dashboard_router
from routes.analytics import router as analytics_router
from routes.admin_uploads import router as admin_uploads_router
from voice_document.route import router as voice_document_router
from voice_document.transcripts import router as voice_transcripts_router
from routes.uploads import router as uploads_router
from routes.logs import router as logs_router
from routes.notification_workflows import router as workflows_router
from routes.coach_upload import router as coach_upload_router
from routes.coach_chat import router as coach_chat_router
from routes.google_drive import router as google_drive_router
from routes.connectors import router as connectors_router
from routes.rbac import router as rbac_router
from routes.audit_logs import router as audit_logs_router
from routes.voice_agents import router as voice_agents_router
from routes.voice_campaigns import router as voice_campaigns_router, sync_router as voice_sync_router
from routes.voice_operations import router as voice_operations_router
from routes.voice_experience import router as voice_experience_router, webhook_router as voice_webhook_router
from routes.voice_access import router as voice_access_router
from routes.voice_surveys import router as voice_surveys_router
from routes.voice_reports import router as voice_reports_router
from roleplay.route import router as roleplay_router, ws_router as roleplay_ws_router

# Import user routes
# from routes.users import router as users_router
# from roleplay.assessment.route import router as roleplay_assessment_router
# from roleplay.assessment.conversation.route import router as roleplay_conversation_router
# from roleplay.realtime_ws.route import router as roleplay_realtime_router
# from roleplay.scenario.route import router as roleplay_scenario_router
# from roleplay.page.route import router as roleplay_page_router
# from roleplay.sessions.route import router as roleplay_sessions_router
from ingestion.embedder import router as embed_router
from routes.ingest_processed_module import router as ingest_processed_module_router
from routes import functions
from config import IS_PRODUCTION

from utils.logging import setup_logging_sanitizer

# Initialize enterprise-grade logging sanitizer across root, uvicorn, and stdout/stderr
setup_logging_sanitizer()



# Create FastAPI app
app = FastAPI(
    title="Lucid Backend API",
    description="Backend API for Lucid Learning Platform",
    version="1.0.0",
    
    docs_url=None if IS_PRODUCTION else "/docs",
    redoc_url=None if IS_PRODUCTION else "/redoc",
    openapi_url=None if IS_PRODUCTION else "/openapi.json"
)


CORS_ALLOWED_ORIGINS = {
    o.rstrip("/")
    for o in [
        FRONTEND_URL,
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "localhost:3000",
        "127.0.0.1:3000",
    ]
    if o
}
CORS_ALLOWED_ORIGIN_REGEX = re.compile(build_cors_origin_regex(CORS_ALLOWED_DOMAINS))


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """Catch-all exception handler that returns a JSONResponse and ensures CORS headers are present.

    This is a safety net: it avoids opaque CORS failures in the browser when an internal
    server error would otherwise return a response without the expected CORS headers.
    """
    import traceback
    from utils.exceptions import ApiException

    # Log the traceback to stdout/stderr so it's visible in server logs
    tb = traceback.format_exc()
    print("[global error]", tb)

    # If this is a FastAPI HTTPException, preserve its status code and detail
    if isinstance(exc, HTTPException):
        # exc.detail can be str or dict
        content = {"detail": exc.detail}
        status_code = exc.status_code
    # If this is a database auth error, return friendly 401
    elif isinstance(exc, UnauthenticatedDatabaseAccessError):
        content = {
            "success": False,
            "detail": "Authentication required to perform this database operation.",
            "code": "RLS_AUTH_CONTEXT_REQUIRED",
            "action": exc.action,
        }
        status_code = 401
    # If we have a known ApiException, use its structured payload and status
    elif isinstance(exc, ApiException):
        content = exc.to_dict()
        status_code = exc.status_code
    else:
        # Generic error payload
        content = {"detail": "Internal Server Error"}
        status_code = 500

    # Ensure CORS headers strictly match allowed origins (prevents reflecting arbitrary untrusted origins)
    headers = {}
    origin = request.headers.get("origin", "")
    if is_cors_origin_allowed(origin, CORS_ALLOWED_ORIGINS, CORS_ALLOWED_ORIGIN_REGEX):
        headers = {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Vary": "Origin",
        }

    return JSONResponse(status_code=status_code, content=content, headers=headers)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(CORS_ALLOWED_ORIGINS),
    allow_origin_regex=CORS_ALLOWED_ORIGIN_REGEX.pattern,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    # Phase 4: browsers can only read these cross-origin if exposed (token-refresh hint, lockout wait time).
    expose_headers=["X-Auth-Refresh", "Retry-After"],
)

# Enable GZip response compression for payloads >= 1KB
app.add_middleware(GZipMiddleware, minimum_size=1000)


logger = logging.getLogger("lucid.backend")


@app.middleware("http")
async def supabase_auth_context_middleware(request: Request, call_next):
    """
    Middleware to automatically extract authentication headers (Bearer token or X-User-ID)
    and scope the global Supabase proxy to the calling user context.
    Always clears the context in a finally block to ensure no context leak between requests.
    """
    # Mobile update gate (off unless MIN_MOBILE_VERSION is set): old builds get a clear 426, not a silent 401.
    from utils.client_gate import mobile_upgrade_required
    _upgrade = mobile_upgrade_required(request.headers, request.url.path)
    if _upgrade:
        return JSONResponse(_upgrade, status_code=426)

    # Same parser as the auth dependencies (case-insensitive scheme), so a header one layer accepts is never skipped by
    # the other (a "bearer x" header used to authenticate in the dependency while this layer saw no token).
    from utils.auth import _extract_bearer_token
    token = _extract_bearer_token(request.headers.get("authorization") or request.headers.get("Authorization"))

    x_user_id = request.headers.get("x-user-id") or request.headers.get("X-User-ID")
    x_company_id = request.headers.get("x-company-id") or request.headers.get("X-Company-ID")

    try:
        set_current_request_info(str(request.url.path), request.method)

        token_verification_failed = False
        if token:
            try:
                from utils.auth import _verify_token, _resolve_internal_user_context, RequestAuth
                claims = _verify_token(token)
                token_user_id = claims.get("uid") or claims.get("user_id") or claims.get("sub")
                email = claims.get("email")
                uid, cid = _resolve_internal_user_context(email, token_user_id, claims)
                if uid:
                    # Strict mode: the company is the verified user's own, never a caller-supplied header.
                    from utils.auth import strict_identity_enabled as _strict
                    resolved_company = cid if _strict() else (cid or x_company_id)
                    # Forward the caller's own verified token to the database when enabled AND the token already
                    # carries this user's signed claims (role/app_user_id/app_company_id). Otherwise keep the
                    # legacy header identity (and the claims sync / X-Auth-Refresh hint will upgrade the token).
                    _db_token = _db_token_exp = None
                    try:
                        from utils.supabase_client import db_token_forward_enabled
                        from utils.firebase_claims import token_claims_match
                        if db_token_forward_enabled() and claims.get("firebase") and token_claims_match(
                            claims, str(uid), cid, None
                        ):
                            _db_token, _db_token_exp = token, float(claims.get("exp") or 0) or None
                    except Exception:
                        _db_token = _db_token_exp = None
                    set_current_user_context(
                        user_id=uid,
                        company_id=resolved_company,
                        email=email,
                        endpoint=str(request.url.path),
                        method=request.method,
                        db_token=_db_token,
                        db_token_exp=_db_token_exp,
                    )
                    request.state.auth_ctx = RequestAuth(
                        user_id=str(uid),
                        email=str(email) if email else None,
                        source="firebase",
                        claims=claims,
                        company_id=str(resolved_company) if resolved_company else None,
                    )
                    request.state.claims = claims
                    try:
                        from utils.firebase_claims import claims_refresh_needed
                        # Only the company read from the database (`cid`) may ever reach a signed claim, never a
                        # caller-supplied header value.
                        request.state.claims_stale = claims_refresh_needed(claims, str(uid), cid)
                    except Exception:
                        request.state.claims_stale = False
            except Exception as exc:
                token_verification_failed = True
                logger.warning(
                    f"[auth middleware] Token verification failed for {request.method} {request.url.path}: {exc}"
                )

        # Only allow fallback to X-User-ID if NO Bearer token was provided.
        # If a Bearer token was supplied but failed verification, do NOT degrade to an untrusted header.
        # Strict mode (AUTH_STRICT_IDENTITY=true): a bare X-User-ID / X-Company-ID never becomes a database identity.
        from utils.auth import strict_identity_enabled as _strict_mode
        if x_user_id and not _strict_mode() and not token_verification_failed and not getattr(request.state, "auth_ctx", None):
            set_current_user_context(
                user_id=x_user_id,
                company_id=x_company_id,
                endpoint=str(request.url.path),
                method=request.method,
            )

        # Phase 3a: a user still holding a one-time password may only change it (off unless AUTH_ONE_TIME_PASSWORD).
        _ctx = getattr(request.state, "auth_ctx", None)
        if _ctx is not None and request.method != "OPTIONS":
            from utils.password_policy import password_gate_response
            _blocked = password_gate_response(_ctx.user_id, request.url.path)
            if _blocked:
                return JSONResponse(_blocked, status_code=403)

        response = await call_next(request)
        if getattr(request.state, "claims_stale", False):
            # Hint for clients: re-fetch the ID token (getIdToken(true)) to pick up the current claims.
            response.headers["X-Auth-Refresh"] = "claims"
        try:
            from utils.auth_telemetry import record_legacy_header_use
            record_legacy_header_use(request)  # observe only: counts X-User-ID / X-Company-ID use
        except Exception:
            pass
        return response
    finally:
        clear_current_user_context()


@app.get("/")
async def root():
    return {"message": "Lucid Backend API is running"}

@app.get("/health")
async def health_check():
    return {"status": "healthy"}

@app.on_event("startup")
async def startup_event():
    import threading

    def _background_loader():
        try:
            print("[Startup] Starting AI models download/load in the background...")
            from task_manager.analyzer.models import load_all_models
            load_all_models()
        except Exception as e:
            print(f"[Startup] Background AI models load error (non-fatal): {e}")

    threading.Thread(target=_background_loader, daemon=True).start()

    # Background WhatsApp periodic dispatcher loop (runs every 60 seconds)
    async def _whatsapp_cron_loop():
        while True:
            try:
                await asyncio.sleep(60)
                from whatsapp.cron import run_whatsapp_cron
                await run_whatsapp_cron()
            except asyncio.CancelledError:
                break
            except Exception as e:
                print(f"[WhatsApp Cron Loop] Non-fatal error: {e}")

    asyncio.create_task(_whatsapp_cron_loop())

    # Leaderboard precomputation is now managed on-demand via Redis Sorted Sets (ZSET)

@app.post("/api/cron/whatsapp-dispatch", tags=["cron"])
async def trigger_whatsapp_cron(_cron: None = Depends(require_cron_caller)):
    """Trigger manual or Cloud Scheduler polling of pending scheduled WhatsApp messages."""
    from whatsapp.cron import run_whatsapp_cron
    await run_whatsapp_cron()
    return {"success": True, "message": "WhatsApp dispatch cron executed successfully"}


@app.on_event("shutdown")
async def shutdown_event():
    try:
        from utils.websocket_manager import manager
        await manager.stop()
    except Exception:
        pass

    try:
        from scheduler import scheduler
        await scheduler.shutdown()
    except Exception:
        pass

    try:
        from utils.auth_socket_manager import auth_socket_manager
        await auth_socket_manager.stop()
    except Exception:
        pass

    try:
        from utils.redis_client import close_redis_client
        close_redis_client()
    except Exception:
        pass

@app.post("/api/cron/refresh_leaderboards", tags=["cron"])
async def trigger_refresh_leaderboards(_cron: None = Depends(require_cron_caller)):
    """Trigger manual or Cloud Scheduler refresh of precomputed company leaderboards into Redis."""
    from utils.db.leaderboard_db import refresh_company_leaderboards
    res = await refresh_company_leaderboards()
    return res

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    from fastapi import Response
    return Response(status_code=204)

# @app.get("/debug/user/{user_id}")
# async def debug_user(user_id: str):
#     """Debug endpoint to check user permissions"""
#     from utils.db.permissions import check_user_permission, check_company_access
#     from utils.supabase_client import supabase
    
#     # Get user info
#     user = supabase.table('users').select('company_id, name').eq('user_id', user_id).single().execute()
    
#     # Get role assignments
#     roles = supabase.table('user_role_assignments').select(', role:roles()').eq('user_id', user_id).eq('is_active', True).execute()
    
#     # Check permissions
#     has_manager = await check_user_permission(user_id, 'manager')
#     company_id = user.data.get('company_id') if user.data else None
#     has_company = await check_company_access(user_id, company_id) if company_id else False
    
#     return {
#         "user": user.data,
#         "roles": roles.data,
#         "has_manager_permission": has_manager,
#         "has_company_access": has_company
#     }


# @app.get("/api/debug/whoami")
# async def debug_whoami(request: Request):
#     """Return the raw request headers and a resolved RequestAuth using the optional auth helper.

#     Useful for debugging what the backend actually receives from the browser (headers,
#     resolved user id via X-User-ID or Authorization bearer token, etc.).
#     """
#     try:
#         from utils.auth import get_request_auth_optional

#         auth_ctx = get_request_auth_optional(
#             authorization=request.headers.get("Authorization"),
#             x_user_id=request.headers.get("X-User-ID"),
#         )
#         auth_data = {
#             "user_id": getattr(auth_ctx, "user_id", None),
#             "email": getattr(auth_ctx, "email", None),
#             "source": getattr(auth_ctx, "source", None),
#         }
#     except Exception as exc:  # pragma: no cover - debugging helper
#         auth_data = {"error": str(exc)}

#     # Return a subset of headers for readability
#     hdrs = {k: v for k, v in request.headers.items()}
#     return {"headers": hdrs, "auth": auth_data}

# Include routers
app.include_router(openai_upload_router, prefix="/api", tags=["openai-upload"])
app.include_router(start_content_generation_router, prefix="/api", tags=["content-generation"])
app.include_router(learning_style_router, prefix="/api", tags=["learning-style"])
app.include_router(gpt_mcq_quiz_router, prefix="/api", tags=["gpt-mcq-quiz"])
app.include_router(gpt_feedback_router, prefix="/api", tags=["gpt-feedback"])
app.include_router(submit_assessment_router, prefix="/api", tags=["submit-assessment"])
app.include_router(training_plan_router, prefix="/api", tags=["training-plan"])
app.include_router(content_generation_progress_router, prefix="/api", tags=["content-generation-progress"])
app.include_router(tts_router, prefix="/api", tags=["text-to-speech"])
app.include_router(gpt_video_generation_router, prefix="/api", tags=["gpt-video-generation"])
app.include_router(generate_infographic_router, prefix="/api", tags=["generate-infographic"])
app.include_router(flashcard_generation_router, prefix="/api", tags=["flashcard-generation"])
app.include_router(generate_mindmap_router, prefix="/api", tags=["generate-mindmap"])
app.include_router(gamification_router)
# app.include_router(roleplay_assessment_router, prefix="/api", tags=["roleplay-assessment"])
# # app.include_router(roleplay_conversation_router, prefix="/api", tags=["roleplay-conversation"])
# app.include_router(roleplay_scenario_router, prefix="/api", tags=["roleplay-scenarios"])
# app.include_router(roleplay_page_router, prefix="/api", tags=["roleplay-page"])
# app.include_router(roleplay_sessions_router, prefix="/api", tags=["roleplay-sessions"])
# app.include_router(roleplay_realtime_router, tags=["roleplay-realtime"])
app.include_router(roleplay_router, prefix="/api", tags=["roleplay"])
app.include_router(roleplay_ws_router, prefix="/api", tags=["roleplay"])
app.include_router(embed_router, prefix="/api", tags=["embeddings"])
app.include_router(ingest_processed_module_router, tags=["processed-module-rag"])
app.include_router(module_chat, prefix="/api", tags=["module-chat"])
# app.include_router(assistant_router, prefix="/api", tags=["assistant"])
# app.include_router(assistant_chat_router, prefix="/api", tags=["assistant-chat"])
app.include_router(change_password_router, prefix="/api", tags=["change-password"])
app.include_router(task_manager_router, prefix="/api", tags=["task-manager"])
app.include_router(career_journeys_router, prefix="/api", tags=["career-journeys"])
app.include_router(stt_router, prefix="/api", tags=["speech-to-text"])
app.include_router(employee_dashboard_router)  # employee dashboard summary router
app.include_router(analytics_router)  # analytics router with dashboard and other analytics endpoints
app.include_router(admin_uploads_router)  # admin uploads router
app.include_router(voice_document_router)  # voice-to-document agent router
app.include_router(voice_transcripts_router)  # voice transcript / daily report router


# Router Includes are here
# app.include_router(users_router, prefix="/api/users", tags=["users Router"])
app.include_router(users.router)  # add this line (place with other app.include_router calls)
app.include_router(functions.router, prefix="/api/functions", tags=["functions"])
app.include_router(roles.router)  # roles router
app.include_router(assessments.router)  # assessments router
app.include_router(companies.router)  # companies router
app.include_router(content_jobs.router)  # content jobs router
app.include_router(content_generation_history.router)  # content generation history router
app.include_router(learning_plan.router)  # learning plan router
app.include_router(learning_style.router)  # learning style router
app.include_router(training_modules.router)  # training modules router
app.include_router(employees.router)  # employees bootstrap router
app.include_router(processed_modules.router)  # processed modules router
app.include_router(dispatch.router)  # dispatch router
app.include_router(module_progress.router)  # module progress router
app.include_router(employee_assessment.router)  # employee assessment router
app.include_router(analytics_export_router)  # analytics export router
app.include_router(notifications.router)
app.include_router(workflows_router)
app.include_router(reports.router)  # notifications router
app.include_router(content_library.router)  # content library router
app.include_router(uploads_router, prefix="/api")
app.include_router(auth.router)
from routes.act_as import router as act_as_router
app.include_router(act_as_router)
app.include_router(unsubscribe.router)

app.include_router(logs_router)
app.include_router(coach_upload_router)
app.include_router(coach_chat_router)
app.include_router(google_drive_router)
app.include_router(connectors_router)
app.include_router(rbac_router)
app.include_router(audit_logs_router)
app.include_router(voice_agents_router)
app.include_router(voice_campaigns_router)
app.include_router(voice_sync_router)
app.include_router(voice_operations_router)
app.include_router(voice_experience_router)
app.include_router(voice_webhook_router)
app.include_router(voice_access_router)
app.include_router(voice_surveys_router)
app.include_router(voice_reports_router)

from interactive_video.route import router as interactive_video_router
app.include_router(interactive_video_router)


if __name__ == "__main__":
    import uvicorn
    from config import HOST, PORT
    uvicorn.run("main:app", host=HOST, port=PORT, reload=True)