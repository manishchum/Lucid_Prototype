from fastapi import APIRouter, Header, Query, HTTPException, Depends, File, UploadFile, Form, Request
from pydantic import BaseModel
from typing import Optional, List
from utils.auth_bridge import get_service_supabase_client
from utils.audit_logger import log_audit_event
import time


from utils.db.companies_db import (
    get_company_by_id,
    get_company_by_name,
    get_company_by_domain,
    list_all_companies,
    create_company,
    update_company,
    delete_company,
    search_companies,
    get_org_templates,
    provision_company_functions,
)

from utils.exceptions import NotFoundError, ValidationError, ConflictError
from utils.redis_client import redis_client, set_cache, get_cache, delete_cache_pattern
from utils.db.permissions import check_user_permission
from utils.auth import get_request_auth_required, get_request_auth_optional, RequestAuth, get_request_auth_gradual, assert_company_access_if_known

router = APIRouter(prefix="/api/companies", tags=["companies"])


class CreateCompanyRequest(BaseModel):
    name: str
    domain: str
    company_logo: str
    learning_style: Optional[bool] = False
    platform_type: Optional[str] = "web"


class UpdateCompanyRequest(BaseModel):
    name: Optional[str] = None
    domain: Optional[str] = None
    company_logo: Optional[str] = None
    learning_style: Optional[bool] = None
    subscription_tier: Optional[str] = None
    subscription_addons: Optional[List[str]] = None
    platform_type: Optional[str] = None


class CustomFunctionEntry(BaseModel):
    function_name: str
    sub_function_name: Optional[str] = None


class ProvisionCompanyFunctionsRequest(BaseModel):
    selected_function_ids: List[str] = []
    custom_entries: List[CustomFunctionEntry] = []


ALLOWED_TIERS = {"tier_1", "tier_2", "tier_3"}
ALLOWED_ADDONS = {
    "lucid_studio",
    "lucid_studio_textual",
    "lucid_studio_podcast",
    "lucid_studio_video",
    "lucid_studio_video_slides",
    "lucid_studio_video_interactive",
    "interactive_video",
    "lucid_studio_mindmap",
    "lucid_studio_infographic",
    "lucid_studio_flashcard",
    "lucid_studio_flashcards",
    "chat_in_studio",
    "chat_in_studio_textual",
    "chat_in_studio_speech",
    "task_management",
    "task_management_textual",
    "task_management_image",
    "task_management_evaluation",
    "task_management_audio",
    "task_management_video",
    "baseline_assessment",
    "kpi",
    "role_play",
    "role_play_openai",
    "role_play_gemini",
    "reports",
    "sprintverse",
    "gamification",
    "platform_web",
    "platform_mobile",
    "platform_both",
    "voice_agent",
    "voice_notes",
    "demo_multimodal_cap_2",
    "ai_coach",
    "coach",
    "send_assigned_sprint_email",
}
ALLOWED_LANGUAGE_CODES = {
    "en",
    "hi",
    "de",
    "ru",
    "fr",
    "it",
    "es",
    "pl",
    "uk",
    "ro",
    "nl",
    "bn",
    "ta",
    "te",
    "mr",
    "kn",
    "pa",
    "gu",
    "ur",
    "or",
}


@router.get("/")
async def list_companies(
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    user_id = auth_ctx.user_id
    """
    List all companies.
    Permission: Super admin only.
    """
    result = await list_all_companies(user_id)
    
    # Unwrap service layer response
    companies = result.get("data") or []
    
    return {
        "success": True,
        "data": {"companies": companies, "count": len(companies)},
        "error": result.get("error")
    }


@router.get("/search")
async def search_companies_route(
    q: str = Query(..., min_length=2, description="Search term (minimum 2 characters)"),
    limit: int = Query(10, ge=1, le=50, description="Maximum number of results"),
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    user_id = auth_ctx.user_id
    """
    Search companies by name (case-insensitive partial match).
    Permission: Public access (for signup), requires minimum 2 characters for privacy.
    """
    result = await search_companies(user_id, q, limit)
    
    # Unwrap service layer response
    companies = result.get("data") or []
    
    return {
        "success": True,
        "data": {"companies": companies, "count": len(companies)},
        "error": result.get("error")
    }


@router.get("/org-templates")
async def get_org_templates_route(
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    """
    Get default function/sub-function templates from function.
    Permission: Super admin/developer.
    """
    result = await get_org_templates(auth_ctx.user_id)

    return {
        "success": True,
        "data": result.get("data") or [],
        "error": result.get("error")
    }


@router.get("/{company_id}")
async def get_company(
    company_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_gradual)
):
    user_id = auth_ctx.user_id
    """
    Get company by ID.
    Permission: the caller's own company (developers: any). The check runs BEFORE the shared cache so a
    cached full company row is never served to someone from another tenant. Anonymous callers are only
    possible while AUTH_STRICT_IDENTITY is off and are counted.
    """
    await assert_company_access_if_known(auth_ctx, company_id)
    cache_key = f"company:{company_id}"

    cached = get_cache(cache_key)

    if cached and isinstance(cached, dict) and cached.get("data"):
        print(f"COMPANY CACHE HIT {cache_key}")
        return cached

    print(f"COMPANY CACHE MISS {cache_key}")

    result = await get_company_by_id(user_id, company_id)

    company = result.get("data") or None

    response_payload = {
        "success": True,
        "data": company,
        "error": result.get("error")
    }

    if company:
        set_cache(
            cache_key,
            response_payload,
            ttl=3600
        )
    else:
        delete_cache_pattern(cache_key)

    return response_payload


@router.get("/by-name/{company_name}")
async def get_company_by_name_route(
    company_name: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_optional)
):
    user_id = auth_ctx.user_id
    """
    Get company by name (case-insensitive).
    Permission: Public access (for signup validation).
    """
    result = await get_company_by_name(user_id, company_name)
    
    # Unwrap service layer response
    company = result.get("data") or None
    
    return {
        "success": True,
        "data": company,
        "error": result.get("error")
    }


@router.get("/by-domain/{domain}")
async def get_company_by_domain_route(
    domain: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_optional)
):
    user_id = auth_ctx.user_id
    """
    Get company by domain.
    Permission: Public access (for signup/email validation).
    """
    result = await get_company_by_domain(user_id, domain)
    
    # Unwrap service layer response
    company = result.get("data") or None
    
    return {
        "success": True,
        "data": company,
        "error": result.get("error")
    }



@router.post("/with-logo")
async def create_company_with_logo_route(
    name: str = Form(...),
    domain: str = Form(...),
    logo: UploadFile = File(...),
    learning_style: bool = Form(False),
    platform_type: str = Form("web"),
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    user_id = auth_ctx.user_id
    supabase = get_service_supabase_client()
    
    safe_ext = "png"
    if logo.filename and "." in logo.filename:
        safe_ext = logo.filename.split(".")[-1].lower()
    
    safe_name = "".join([c if c.isalnum() else "-" for c in name.lower()]).strip("-")
    logo_path = f"companies/{safe_name}-{int(time.time()*1000)}.{safe_ext}"
    
    try:
        content = await logo.read()
        res = supabase.storage.from_("logos").upload(
            logo_path,
            content,
            {"content-type": logo.content_type, "upsert": "true"}
        )
        
        public_url = supabase.storage.from_("logos").get_public_url(logo_path)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to upload logo: {str(e)}")
        
    company_data = {
        "name": name,
        "domain": domain,
        "company_logo": public_url,
        "platform_type": platform_type,
    }
    
    result = await create_company(user_id, company_data)
    redis_client.delete("all_active_companies_light")
    company = result.get("data") or None
    created_company_id = company.get("company_id") if isinstance(company, dict) else None

    # Audit log company creation
    await log_audit_event(
        action="COMPANY_CREATED",
        action_category="TENANT",
        target_type="company",
        target_id=str(created_company_id) if created_company_id else None,
        target_name=name,
        company_id=str(created_company_id) if created_company_id else None,
        request=http_request,
        auth_ctx=auth_ctx,
        details=company_data,
        status="SUCCESS" if not result.get("error") else "FAILED",
        error_message=result.get("error"),
    )
    
    return {
        "success": True,
        "data": company,
        "error": result.get("error")
    }

@router.post("/")
async def create_company_route(
    request: CreateCompanyRequest,
    http_request: Request,
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    user_id = auth_ctx.user_id
    """
    Create a new company.
    Permission: Super admin OR public signup (no auth required).
    """
    company_data = request.dict()
    result = await create_company(user_id, company_data)
    redis_client.delete("all_active_companies_light")
    
    # Unwrap service layer response
    company = result.get("data") or None
    created_company_id = company.get("company_id") if isinstance(company, dict) else None

    # Audit log company creation
    await log_audit_event(
        action="COMPANY_CREATED",
        action_category="TENANT",
        target_type="company",
        target_id=str(created_company_id) if created_company_id else None,
        target_name=request.name,
        company_id=str(created_company_id) if created_company_id else None,
        request=http_request,
        auth_ctx=auth_ctx,
        details=company_data,
        status="SUCCESS" if not result.get("error") else "FAILED",
        error_message=result.get("error"),
    )
    
    return {
        "success": True,
        "data": company,
        "error": result.get("error")
    }


@router.post("/{company_id}/provision-functions")
async def provision_company_functions_route(
    company_id: str,
    request: ProvisionCompanyFunctionsRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    """
    Provision function/sub_function rows for a company based on selected
    function templates and optional custom entries.
    Permission: Super admin/developer.
    """
    result = await provision_company_functions(
        auth_ctx.user_id,
        company_id,
        selected_function_ids=request.selected_function_ids,
        custom_entries=[entry.dict() for entry in request.custom_entries],
    )

    return {
        "success": True,
        "data": result.get("data"),
        "error": result.get("error")
    }


@router.put("/{company_id}")
async def update_company_route(
    company_id: str,
    request: UpdateCompanyRequest,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    user_id = auth_ctx.user_id
    """
    Update company details.
    Permission: Admin+ of the company.
    """
    update_data = request.dict(exclude_none=True)

    allowed_tiers = ALLOWED_TIERS
    allowed_addons = ALLOWED_ADDONS
    allowed_language_codes = ALLOWED_LANGUAGE_CODES

    if "platform_type" in update_data:
        normalized_platform = str(update_data["platform_type"]).strip().lower()
        if normalized_platform not in ("web", "mobile", "both"):
            raise HTTPException(
                status_code=400,
                detail="platform_type must be one of: web, mobile, both"
            )
        update_data["platform_type"] = normalized_platform

    if "subscription_tier" in update_data:
        normalized_tier = str(update_data["subscription_tier"]).strip().lower()
        if normalized_tier not in allowed_tiers:
            raise HTTPException(
                status_code=400,
                detail="subscription_tier must be one of: tier_1, tier_2, tier_3"
            )
        update_data["subscription_tier"] = normalized_tier

    if "subscription_addons" in update_data:
        raw_addons = update_data.get("subscription_addons") or []
        normalized_addons = []
        for addon in raw_addons:
            normalized = str(addon).strip().lower().replace("-", "_").replace(" ", "_")
            if (normalized in allowed_addons or normalized in allowed_language_codes) and normalized not in normalized_addons:
                normalized_addons.append(normalized)

        # Ensure the parent lucid_studio_video addon is present when any child video feature is enabled.
        if any(child in normalized_addons for child in (
            "lucid_studio_video_slides",
            "lucid_studio_video_interactive",
            "interactive_video",
        )) and "lucid_studio_video" not in normalized_addons:
            normalized_addons.insert(0, "lucid_studio_video")

        # Ensure the parent lucid_studio addon is present when any child Lucid Studio feature is enabled.
        if any(child in normalized_addons for child in (
            "lucid_studio_textual",
            "lucid_studio_podcast",
            "lucid_studio_video",
            "lucid_studio_video_slides",
            "lucid_studio_video_interactive",
            "interactive_video",
            "lucid_studio_mindmap",
            "lucid_studio_infographic",
            "lucid_studio_flashcard",
            "lucid_studio_flashcards",
        )) and "lucid_studio" not in normalized_addons:
            normalized_addons.insert(0, "lucid_studio")

        # Ensure the parent chat_in_studio addon is present when any child chat feature is enabled.
        if any(child in normalized_addons for child in (
            "chat_in_studio_textual",
            "chat_in_studio_speech",
        )) and "chat_in_studio" not in normalized_addons:
            normalized_addons.insert(0, "chat_in_studio")

        # Ensure the parent task_management addon is present when any child task management feature is enabled.
        if any(child in normalized_addons for child in (
            "task_management_textual",
            "task_management_image",
            "task_management_evaluation",
            "task_management_audio",
            "task_management_video",
        )) and "task_management" not in normalized_addons:
            normalized_addons.insert(0, "task_management")

        # Ensure the parent role_play addon is present when role_play_openai or role_play_gemini is enabled.
        if any(child in normalized_addons for child in (
            "role_play_openai",
            "role_play_gemini",
        )) and "role_play" not in normalized_addons:
            normalized_addons.insert(0, "role_play")

        # Ensure mutually exclusive selection between role_play_openai and role_play_gemini.
        if "role_play_openai" in normalized_addons and "role_play_gemini" in normalized_addons:
            raise HTTPException(
                status_code=400,
                detail="Only one of 'role_play_openai' or 'role_play_gemini' can be enabled at a time."
            )

        # Ensure mutually exclusive selection between lucid_studio_video_slides and lucid_studio_video_interactive.
        has_interactive = "lucid_studio_video_interactive" in normalized_addons or "interactive_video" in normalized_addons
        has_slides = "lucid_studio_video_slides" in normalized_addons
        if has_slides and has_interactive:
            raise HTTPException(
                status_code=400,
                detail="Only one video generation mode ('lucid_studio_video_slides' or 'lucid_studio_video_interactive') can be enabled at a time."
            )

        # If lucid_studio_video is enabled without a child mode, default to lucid_studio_video_slides
        if "lucid_studio_video" in normalized_addons and not any(child in normalized_addons for child in (
            "lucid_studio_video_slides",
            "lucid_studio_video_interactive",
            "interactive_video",
        )):
            normalized_addons.append("lucid_studio_video_slides")

        # Keep interactive_video and lucid_studio_video_interactive in sync
        if "interactive_video" in normalized_addons and "lucid_studio_video_interactive" not in normalized_addons:
            normalized_addons.append("lucid_studio_video_interactive")
        elif "lucid_studio_video_interactive" in normalized_addons and "interactive_video" not in normalized_addons:
            normalized_addons.append("interactive_video")

        update_data["subscription_addons"] = normalized_addons

    if "subscription_tier" in update_data or "subscription_addons" in update_data or "platform_type" in update_data:
        is_developer = await check_user_permission(user_id, "developer")
        if not is_developer:
            raise HTTPException(
                status_code=403,
                detail="Permission denied: Developer access required for company access plans"
            )

    result = await update_company(user_id, company_id, update_data)
    
    redis_client.delete("all_active_companies_light")
    redis_client.delete(f"company:{company_id}")  # Invalidate cache on update
    redis_client.delete(f"company_static:{company_id}")  # Invalidate static metadata cache for employee dashboard
    redis_client.delete(f"company_addons:{company_id}")  # Invalidate addon permission cache
    redis_client.delete(f"company:addons:{company_id}")  # Invalidate policy evaluator addon cache
    delete_cache_pattern("dashboard_summary:*")  # Invalidate all user dashboard summary caches to apply new feature gating
    # Unwrap service layer response
    company = result.get("data") or None

    # Audit log company modification
    await log_audit_event(
        action="COMPANY_UPDATED",
        action_category="TENANT",
        target_type="company",
        target_id=company_id,
        target_name=company.get("name") if isinstance(company, dict) else None,
        company_id=company_id,
        request=http_request,
        auth_ctx=auth_ctx,
        changes={"updated_fields": update_data},
        status="SUCCESS" if not result.get("error") else "FAILED",
        error_message=result.get("error"),
    )
    
    return {
        "success": True,
        "data": company,
        "error": result.get("error")
    }


@router.delete("/{company_id}")
async def delete_company_route(
    company_id: str,
    http_request: Request = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required)
):
    user_id = auth_ctx.user_id
    """
    Delete a company.
    Permission: Super admin only.
    """
    result = await delete_company(user_id, company_id)
    redis_client.delete("all_active_companies_light")
    redis_client.delete(f"company:{company_id}")  # Invalidate cache on delete
    redis_client.delete(f"company_addons:{company_id}")
    # Unwrap service layer response
    deleted = result.get("data") or None

    # Audit log company deletion
    await log_audit_event(
        action="COMPANY_DELETED",
        action_category="TENANT",
        target_type="company",
        target_id=company_id,
        company_id=company_id,
        request=http_request,
        auth_ctx=auth_ctx,
        status="SUCCESS" if not result.get("error") else "FAILED",
        error_message=result.get("error"),
    )
    
    return {
        "success": True,
        "data": deleted,
        "error": result.get("error")
    }
