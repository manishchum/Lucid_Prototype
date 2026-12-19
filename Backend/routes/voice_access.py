from __future__ import annotations

from typing import Any, Dict, List
from fastapi import APIRouter, Depends, HTTPException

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
