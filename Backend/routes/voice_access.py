from __future__ import annotations

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from services.voice.voice_access_service import (
    CampaignCompaniesAllocationRequest,
    CompanyAllocationItem,
    CompanyCampaignAllocationRequest,
    CompanyEmployeeAccessSummary,
    EmployeeCampaignAccessItem,
    EmployeeCampaignPermissionRequest,
    GlobalCatalogCampaignItem,
    GlobalCampaignUpdateRequest,
    VoiceAccessService,
)
from utils.auth import (
    RequestAuth,
    get_effective_company_id,
    get_request_auth_required,
    require_company_admin,
)
from utils.db.permissions import check_user_permission

router = APIRouter(
    prefix="/api/voice/access",
    tags=["Voice Agents Access Control"],
)


async def _require_workfloww_admin(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> RequestAuth:
    is_dev = await check_user_permission(str(auth_ctx.user_id), "developer")
    if not is_dev:
        raise HTTPException(
            status_code=403,
            detail="Forbidden: Workfloww developer privileges required.",
        )
    return auth_ctx


@router.get("/assigned-campaigns", response_model=List[GlobalCatalogCampaignItem])
async def list_assigned_campaigns_for_role(
    company_id: Optional[str] = Query(default=None),
    eff_company_id: str = Depends(get_effective_company_id),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> List[GlobalCatalogCampaignItem]:
    """List campaigns assigned via voice_agent_access for Manager/Admin (own company) or Super Admin/Developer."""
    from datetime import datetime, timezone
    from utils.supabase_client import supabase_admin

    user_id = str(auth_ctx.user_id)
    is_dev = await check_user_permission(user_id, "developer")
    is_sa = is_dev or await check_user_permission(user_id, "super_admin")

    if not is_sa:
        now_iso = datetime.now(timezone.utc).isoformat()
        allowed = False
        resp = (
            supabase_admin.table("user_role_assignments")
            .select("scope_type, scope_id, is_active, expires_at, role:roles(name)")
            .eq("user_id", user_id)
            .execute()
        )
        for row in resp.data or []:
            if row.get("is_active") is False:
                continue
            exp = row.get("expires_at")
            if exp and str(exp) <= now_iso:
                continue
            role_node = row.get("role") or {}
            if isinstance(role_node, list) and role_node:
                role_node = role_node[0]
            rname = str((role_node or {}).get("name") or "").strip().upper()
            stype = str(row.get("scope_type") or "").strip().upper()
            sid = str(row.get("scope_id") or "").strip()
            if stype == "COMPANY" and sid == eff_company_id and rname in ("SUPER_ADMIN", "ADMIN", "MANAGER", "DEVELOPER"):
                allowed = True
                break
        if not allowed:
            raise HTTPException(status_code=403, detail="Forbidden: Admin, Manager, or Developer privileges required.")

    return VoiceAccessService().list_assigned_campaigns(
        company_id=eff_company_id,
        is_super_admin_or_dev=is_sa,
        filter_company_id=company_id,
    )


@router.get("/global/campaigns", response_model=List[GlobalCatalogCampaignItem])
async def list_global_campaign_catalog(
    _auth_ctx: RequestAuth = Depends(_require_workfloww_admin),
) -> List[GlobalCatalogCampaignItem]:
    """List all campaigns in the global catalog with company allocation summaries."""
    return VoiceAccessService().list_global_catalog()


@router.patch("/global/campaigns/{campaign_id}", response_model=GlobalCatalogCampaignItem)
async def update_global_campaign_catalog_item(
    campaign_id: str,
    payload: GlobalCampaignUpdateRequest,
    _auth_ctx: RequestAuth = Depends(_require_workfloww_admin),
) -> GlobalCatalogCampaignItem:
    """Mark a campaign as global or update its catalog status."""
    return VoiceAccessService().update_global_campaign(campaign_id=campaign_id, req=payload)


@router.put("/global/campaigns/{campaign_id}/companies", response_model=GlobalCatalogCampaignItem)
async def set_global_campaign_companies(
    campaign_id: str,
    payload: CampaignCompaniesAllocationRequest,
    auth_ctx: RequestAuth = Depends(_require_workfloww_admin),
) -> GlobalCatalogCampaignItem:
    """Assign or unassign multiple companies for a global outbound campaign."""
    return VoiceAccessService().set_campaign_companies(
        campaign_id=campaign_id,
        company_ids=payload.company_ids,
        granted_by=str(auth_ctx.user_id),
    )


@router.get("/companies/{company_id}/campaigns", response_model=List[CompanyAllocationItem])
async def list_company_campaign_allocations(
    company_id: str,
    _verified_company_id: str = Depends(require_company_admin),
) -> List[CompanyAllocationItem]:
    """List campaigns available for allocation to the target company."""
    return VoiceAccessService().list_company_allocations(company_id=company_id)


@router.put("/companies/{company_id}/campaigns")
async def update_company_campaign_allocations(
    company_id: str,
    payload: CompanyCampaignAllocationRequest,
    _verified_company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> Dict[str, Any]:
    """Allocate selected campaigns to the target company."""
    return VoiceAccessService().set_company_allocations(
        company_id=company_id,
        campaign_ids=payload.campaign_ids,
        granted_by=str(auth_ctx.user_id),
    )


@router.delete("/companies/{company_id}/campaigns/{campaign_id}")
async def revoke_company_campaign_allocation(
    company_id: str,
    campaign_id: str,
    _verified_company_id: str = Depends(require_company_admin),
) -> Dict[str, Any]:
    """Revoke a campaign allocation from the target company."""
    return VoiceAccessService().revoke_company_allocation(
        company_id=company_id,
        campaign_id=campaign_id,
    )


@router.get("/companies/{company_id}/employees", response_model=List[CompanyEmployeeAccessSummary])
async def list_company_employees_access(
    company_id: str,
    _verified_company_id: str = Depends(require_company_admin),
) -> List[CompanyEmployeeAccessSummary]:
    """List active employees in a company along with their assigned campaign counts."""
    return VoiceAccessService().list_company_employees_with_access(company_id=company_id)


@router.get(
    "/companies/{company_id}/employees/{user_id}/campaigns",
    response_model=List[EmployeeCampaignAccessItem],
)
async def get_employee_campaign_permissions(
    company_id: str,
    user_id: str,
    _verified_company_id: str = Depends(require_company_admin),
) -> List[EmployeeCampaignAccessItem]:
    """Fetch an employee's campaign permissions bounded by company allocations."""
    return VoiceAccessService().get_employee_campaigns(company_id=company_id, user_id=user_id)


@router.put("/companies/{company_id}/employees/{user_id}/campaigns")
async def set_employee_campaign_permissions(
    company_id: str,
    user_id: str,
    payload: EmployeeCampaignPermissionRequest,
    _verified_company_id: str = Depends(require_company_admin),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
) -> Dict[str, Any]:
    """Assign or revoke campaigns for a specific employee."""
    return VoiceAccessService().set_employee_campaigns(
        company_id=company_id,
        user_id=user_id,
        campaign_ids=payload.campaign_ids,
        granted_by=str(auth_ctx.user_id),
    )
