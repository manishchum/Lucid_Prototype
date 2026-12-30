from __future__ import annotations

from datetime import datetime
import logging
import math
from typing import Any, Dict, List, Literal, Optional, Set
import re
import regex as regex_lib
from fastapi import HTTPException
from pydantic import BaseModel, Field, model_validator

from utils.supabase_client import supabase_admin

logger = logging.getLogger(__name__)

_VAR_KEY_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_RESERVED_VAR_KEYS = frozenset({"_lucid_employee_id", "employee_id", "user_id", "user_phone_number"})
_ALLOWED_VALIDATION_KEYS_BY_TYPE: Dict[str, Set[str]] = {
    "text": {"min_length", "max_length", "pattern"},
    "number": {"min", "max", "integer_only"},
    "date": {"format", "min_date", "max_date"},
    "select": set(),
    "boolean": set(),
}
_MAX_REGEX_LEN = 256
_REDOS_NESTED_QUANTIFIER_RE = re.compile(r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)[+*{]")


def _is_unsafe_regex(pattern: str) -> bool:
    """Reject obvious catastrophic-backtracking nested quantifier patterns."""
    return bool(_REDOS_NESTED_QUANTIFIER_RE.search(pattern))


def _validate_variable_rules_config(var_key: str, var_type: str, raw_val: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Validate and normalize the type-specific validation configuration object."""
    if raw_val is None:
        return None
    if not isinstance(raw_val, dict):
        raise ValueError(f"Validation config for '{var_key}' must be an object.")
    allowed_keys = _ALLOWED_VALIDATION_KEYS_BY_TYPE.get(var_type, set())
    unknown_keys = set(raw_val.keys()) - allowed_keys
    if unknown_keys:
        raise ValueError(
            f"Unsupported validation properties for '{var_key}' ({var_type}): {', '.join(sorted(unknown_keys))}."
        )

    cleaned: Dict[str, Any] = {}
    if var_type == "text":
        min_len = raw_val.get("min_length")
        max_len = raw_val.get("max_length")
        pattern = raw_val.get("pattern")
        if min_len is not None:
            if isinstance(min_len, bool) or not isinstance(min_len, int) or min_len < 0:
                raise ValueError(f"min_length for '{var_key}' must be a non-negative integer.")
            cleaned["min_length"] = min_len
        if max_len is not None:
            if isinstance(max_len, bool) or not isinstance(max_len, int) or max_len < 1 or max_len > 5000:
                raise ValueError(f"max_length for '{var_key}' must be an integer between 1 and 5000.")
            cleaned["max_length"] = max_len
        if min_len is not None and max_len is not None and min_len > max_len:
            raise ValueError(f"min_length cannot exceed max_length for '{var_key}'.")
        if pattern is not None and str(pattern).strip():
            pat_str = str(pattern)
            if len(pat_str) > _MAX_REGEX_LEN:
                raise ValueError(f"Regex pattern for '{var_key}' exceeds {_MAX_REGEX_LEN} characters.")
            if _is_unsafe_regex(pat_str):
                raise ValueError(f"Unsafe regex pattern for '{var_key}': nested quantifiers are not allowed.")
            try:
                compiled = regex_lib.compile(pat_str)
                compiled.search("", timeout=0.05)
            except (regex_lib.error, re.error, TimeoutError) as exc:
                raise ValueError(f"Invalid regex pattern for '{var_key}': {exc}") from exc
            cleaned["pattern"] = pat_str
        elif "pattern" in raw_val:
            cleaned["pattern"] = None

    elif var_type == "number":
        min_v = raw_val.get("min")
        max_v = raw_val.get("max")
        int_only = raw_val.get("integer_only")
        if min_v is not None:
            if isinstance(min_v, bool) or not isinstance(min_v, (int, float)) or not math.isfinite(min_v):
                raise ValueError(f"min for '{var_key}' must be a finite number.")
            cleaned["min"] = min_v
        if max_v is not None:
            if isinstance(max_v, bool) or not isinstance(max_v, (int, float)) or not math.isfinite(max_v):
                raise ValueError(f"max for '{var_key}' must be a finite number.")
            cleaned["max"] = max_v
        if min_v is not None and max_v is not None and min_v > max_v:
            raise ValueError(f"min cannot exceed max for '{var_key}'.")
        if int_only is not None:
            if not isinstance(int_only, bool):
                raise ValueError(f"integer_only for '{var_key}' must be a boolean.")
            cleaned["integer_only"] = int_only

    elif var_type == "date":
        fmt = raw_val.get("format")
        min_d = raw_val.get("min_date")
        max_d = raw_val.get("max_date")
        if fmt is not None:
            if str(fmt).strip() != "YYYY-MM-DD":
                raise ValueError(f"Unsupported date format '{fmt}' for '{var_key}' (only YYYY-MM-DD is supported).")
            cleaned["format"] = "YYYY-MM-DD"
        parsed_min = None
        parsed_max = None
        if min_d is not None and str(min_d).strip():
            s_min = str(min_d).strip()
            if s_min.lower() == "today":
                cleaned["min_date"] = "today"
            else:
                try:
                    parsed_min = datetime.strptime(s_min, "%Y-%m-%d").date()
                except ValueError as exc:
                    raise ValueError(f"Invalid min_date '{s_min}' for '{var_key}' (expected YYYY-MM-DD or 'today').") from exc
                cleaned["min_date"] = s_min
        elif "min_date" in raw_val:
            cleaned["min_date"] = None
        if max_d is not None and str(max_d).strip():
            s_max = str(max_d).strip()
            if s_max.lower() == "today":
                cleaned["max_date"] = "today"
            else:
                try:
                    parsed_max = datetime.strptime(s_max, "%Y-%m-%d").date()
                except ValueError as exc:
                    raise ValueError(f"Invalid max_date '{s_max}' for '{var_key}' (expected YYYY-MM-DD or 'today').") from exc
                cleaned["max_date"] = s_max
        elif "max_date" in raw_val:
            cleaned["max_date"] = None
        if parsed_min is not None and parsed_max is not None and parsed_min > parsed_max:
            raise ValueError(f"min_date cannot be after max_date for '{var_key}'.")

    return cleaned or None


class CampaignInputVariable(BaseModel):
    key: str = Field(..., min_length=1, max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    type: Literal["text", "number", "select", "boolean", "date"] = "text"
    required: bool = True
    options: Optional[List[str]] = None
    description: Optional[str] = Field(default=None, max_length=500)
    active: bool = True
    validation: Optional[Dict[str, Any]] = None

    @model_validator(mode="after")
    def _validate_var(self) -> "CampaignInputVariable":
        self.key = self.key.strip()
        self.label = self.label.strip()
        if not _VAR_KEY_RE.match(self.key):
            raise ValueError(f"Invalid variable key '{self.key}': use letters, digits, and underscores only.")
        if self.key.lower() in _RESERVED_VAR_KEYS:
            raise ValueError(f"Variable key '{self.key}' is reserved and cannot be used.")
        if self.type == "select":
            cleaned_opts = list(dict.fromkeys(str(o).strip() for o in (self.options or []) if str(o).strip()))
            if not cleaned_opts:
                raise ValueError(f"Select variable '{self.key}' must define at least one option.")
            self.options = cleaned_opts
        else:
            self.options = None
        if self.description is not None:
            self.description = self.description.strip() or None
        self.validation = _validate_variable_rules_config(self.key, self.type, self.validation)
        return self


class GlobalCampaignUpdateRequest(BaseModel):
    is_global: Optional[bool] = None
    catalog_status: Optional[str] = Field(default=None, pattern="^(active|archived|draft)$")
    input_variables: Optional[List[CampaignInputVariable]] = None

    @model_validator(mode="after")
    def _validate_unique_keys(self) -> "GlobalCampaignUpdateRequest":
        if self.input_variables is not None:
            seen: Set[str] = set()
            for v in self.input_variables:
                lk = v.key.lower()
                if lk in seen:
                    raise ValueError(f"Duplicate variable key '{v.key}' in input_variables.")
                seen.add(lk)
        return self


class CompanyCampaignAllocationRequest(BaseModel):
    campaign_ids: List[str] = Field(default_factory=list)


class CampaignCompaniesAllocationRequest(BaseModel):
    company_ids: List[str] = Field(default_factory=list)


class EmployeeCampaignPermissionRequest(BaseModel):
    campaign_ids: List[str] = Field(default_factory=list)


class GlobalCatalogCampaignItem(BaseModel):
    id: str
    sarvam_campaign_id: str
    campaign_name: str
    description: Optional[str] = None
    campaign_status: str
    sarvam_agent_id: Optional[str] = None
    sarvam_app_version: Optional[int] = None
    agent_name: Optional[str] = None
    is_global: bool = False
    catalog_status: str = "active"
    is_active: bool = True
    allocated_company_count: int = 0
    allocated_companies: List[Dict[str, str]] = Field(default_factory=list)
    input_variables: List[Dict[str, Any]] = Field(default_factory=list)


class CompanyAllocationItem(BaseModel):
    id: str
    sarvam_campaign_id: str
    campaign_name: str
    description: Optional[str] = None
    campaign_status: str
    agent_name: Optional[str] = None
    is_global: bool = False
    catalog_status: str = "active"
    allocated: bool = False


class CompanyEmployeeAccessSummary(BaseModel):
    user_id: str
    name: str
    email: Optional[str] = None
    role: str = "USER"
    is_active: bool = True
    assigned_campaign_count: int = 0
    assigned_campaign_ids: List[str] = Field(default_factory=list)


class EmployeeCampaignAccessItem(BaseModel):
    id: str
    sarvam_campaign_id: str
    campaign_name: str
    description: Optional[str] = None
    campaign_status: str
    agent_name: Optional[str] = None
    assigned: bool = False


def _raise_access_db_error(exc: Exception, operation: str) -> None:
    msg = str(exc)
    if "PGRST205" in msg or "42P01" in msg or "does not exist" in msg:
        raise HTTPException(
            status_code=503,
            detail="Voice access tables are not initialized. Please run Backend/migrations/20261209_voice_global_catalog_and_access.sql.",
        ) from exc
    logger.exception("VoiceAccessService DB error during %s", operation)
    raise HTTPException(status_code=500, detail=f"Database error during {operation}.") from exc


class VoiceAccessService:
    """Centralized two-level (company + employee) Voice Agents campaign access control."""

    def _get_agent_name_map(self) -> Dict[str, str]:
        try:
            resp = supabase_admin.table("outbound_agents").select("id, external_agent_name").execute()
            return {str(r["id"]): str(r.get("external_agent_name") or "") for r in (resp.data or [])}
        except Exception:
            return {}

    def _get_company_name_map(self) -> Dict[str, str]:
        try:
            resp = supabase_admin.table("companies").select("company_id, name").execute()
            return {str(r["company_id"]): str(r.get("name") or "") for r in (resp.data or [])}
        except Exception:
            return {}

    def _company_has_voice_agent_addon(self, company_id: str) -> bool:
        try:
            resp = (
                supabase_admin.table("companies")
                .select("subscription_addons, is_company_active")
                .eq("company_id", company_id)
                .maybe_single()
                .execute()
            )
            if not resp.data:
                return False
            if resp.data.get("is_company_active") is False:
                return False
            addons = {str(a).strip().lower() for a in (resp.data.get("subscription_addons") or [])}
            return "voice_agent" in addons
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Global Catalog Administration (Workfloww / Super Admin)
    # ------------------------------------------------------------------
    def list_global_catalog(self) -> List[GlobalCatalogCampaignItem]:
        try:
            camps = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .eq("is_active", True)
                .order("updated_at", desc=True)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "list_global_catalog")

        try:
            allocs = (
                supabase_admin.table("voice_agent_access")
                .select("company_id, campaign_id")
                .eq("access_type", "company")
                .eq("is_active", True)
                .execute()
            ).data or []
        except Exception:
            allocs = []

        agent_names = self._get_agent_name_map()
        company_names = self._get_company_name_map()

        # Deduplicate by (provider, sarvam_campaign_id) so campaigns synced across
        # multiple companies only appear once in the catalog.
        deduped_by_ext: Dict[tuple[str, str], Dict[str, Any]] = {}
        ext_by_row_id: Dict[str, tuple[str, str]] = {}
        for c in camps:
            key = (str(c.get("provider") or "sarvam"), str(c.get("sarvam_campaign_id") or c["id"]))
            ext_by_row_id[str(c["id"])] = key
            existing = deduped_by_ext.get(key)
            if existing is None:
                deduped_by_ext[key] = c
            else:
                # Prefer global/master row (company_id IS NULL or is_global=True)
                existing_score = (1 if existing.get("is_global") else 0, 1 if existing.get("company_id") is None else 0)
                new_score = (1 if c.get("is_global") else 0, 1 if c.get("company_id") is None else 0)
                if new_score > existing_score:
                    deduped_by_ext[key] = c

        allocs_by_ext: Dict[tuple[str, str], Dict[str, Dict[str, str]]] = {}
        for a in allocs:
            cid = str(a["company_id"])
            camp_id = str(a["campaign_id"])
            key = ext_by_row_id.get(camp_id)
            if not key:
                continue
            allocs_by_ext.setdefault(key, {})[cid] = {
                "company_id": cid,
                "company_name": company_names.get(cid, cid),
            }

        items: List[GlobalCatalogCampaignItem] = []
        for key, c in deduped_by_ext.items():
            cid = str(c["id"])
            comp_list = list(allocs_by_ext.get(key, {}).values())
            raw_vars = c.get("input_variables") if isinstance(c.get("input_variables"), list) else []
            items.append(
                GlobalCatalogCampaignItem(
                    id=cid,
                    sarvam_campaign_id=str(c.get("sarvam_campaign_id") or ""),
                    campaign_name=str(c.get("campaign_name") or "Untitled Campaign"),
                    description=c.get("description"),
                    campaign_status=str(c.get("campaign_status") or "unknown"),
                    sarvam_agent_id=c.get("sarvam_agent_id"),
                    sarvam_app_version=c.get("sarvam_app_version"),
                    agent_name=agent_names.get(str(c.get("outbound_agent_id") or "")),
                    is_global=bool(c.get("is_global", False)),
                    catalog_status=str(c.get("catalog_status") or "active"),
                    is_active=bool(c.get("is_active", True)),
                    allocated_company_count=len(comp_list),
                    allocated_companies=comp_list,
                    input_variables=raw_vars,
                )
            )
        return items

    def list_assigned_campaigns(
        self,
        *,
        company_id: str,
        is_super_admin_or_dev: bool,
        filter_company_id: Optional[str] = None,
    ) -> List[GlobalCatalogCampaignItem]:
        """Return ONLY campaigns actively assigned via voice_agent_access (access_type='company')."""
        target_company = (
            filter_company_id
            if (is_super_admin_or_dev and filter_company_id)
            else company_id
        )
        all_catalog = self.list_global_catalog()
        if target_company == "all" and is_super_admin_or_dev:
            return [c for c in all_catalog if c.allocated_company_count > 0]
        return [
            c
            for c in all_catalog
            if any(comp.get("company_id") == target_company for comp in (c.allocated_companies or []))
        ]

    def update_global_campaign(
        self, campaign_id: str, req: GlobalCampaignUpdateRequest
    ) -> GlobalCatalogCampaignItem:
        updates: Dict[str, Any] = {}
        if req.is_global is not None:
            updates["is_global"] = req.is_global
        if req.catalog_status is not None:
            updates["catalog_status"] = req.catalog_status
        if req.input_variables is not None:
            updates["input_variables"] = [v.model_dump() for v in req.input_variables]
        if not updates:
            raise HTTPException(status_code=400, detail="No fields provided to update.")

        try:
            resp = (
                supabase_admin.table("outbound_campaigns")
                .update(updates)
                .eq("id", campaign_id)
                .execute()
            )
        except Exception as exc:
            _raise_access_db_error(exc, "update_global_campaign")

        if not resp.data:
            raise HTTPException(status_code=404, detail="Campaign not found")

        for item in self.list_global_catalog():
            if item.id == campaign_id:
                return item
        raise HTTPException(status_code=404, detail="Campaign not found")

    # ------------------------------------------------------------------
    # Company-Level Campaign Allocations
    # ------------------------------------------------------------------
    def _get_company_allocated_campaign_ids(self, company_id: str) -> Set[str]:
        try:
            resp = (
                supabase_admin.table("voice_agent_access")
                .select("campaign_id")
                .eq("company_id", company_id)
                .eq("access_type", "company")
                .eq("is_active", True)
                .execute()
            )
            return {str(r["campaign_id"]) for r in (resp.data or [])}
        except Exception as exc:
            _raise_access_db_error(exc, "_get_company_allocated_campaign_ids")
            return set()

    def list_company_allocations(self, company_id: str) -> List[CompanyAllocationItem]:
        try:
            camps = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .eq("is_active", True)
                .order("campaign_name", desc=False)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "list_company_allocations")

        allocated_ids = self._get_company_allocated_campaign_ids(company_id)
        agent_names = self._get_agent_name_map()

        items: List[CompanyAllocationItem] = []
        for c in camps:
            # Show global campaigns or campaigns owned by this company
            owner_cid = c.get("company_id")
            is_global = bool(c.get("is_global", False))
            if not is_global and owner_cid and str(owner_cid) != str(company_id):
                continue
            cid = str(c["id"])
            items.append(
                CompanyAllocationItem(
                    id=cid,
                    sarvam_campaign_id=str(c.get("sarvam_campaign_id") or ""),
                    campaign_name=str(c.get("campaign_name") or "Untitled Campaign"),
                    description=c.get("description"),
                    campaign_status=str(c.get("campaign_status") or "unknown"),
                    agent_name=agent_names.get(str(c.get("outbound_agent_id") or "")),
                    is_global=is_global,
                    catalog_status=str(c.get("catalog_status") or "active"),
                    allocated=cid in allocated_ids,
                )
            )
        return items

    def set_company_allocations(
        self,
        *,
        company_id: str,
        campaign_ids: List[str],
        granted_by: str,
    ) -> Dict[str, Any]:
        target_ids = list(dict.fromkeys(str(cid).strip() for cid in campaign_ids if str(cid).strip()))

        try:
            existing_rows = (
                supabase_admin.table("voice_agent_access")
                .select("id, campaign_id, is_active")
                .eq("company_id", company_id)
                .eq("access_type", "company")
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "set_company_allocations")

        existing_by_camp = {str(r["campaign_id"]): r for r in existing_rows}

        for cid in target_ids:
            if cid in existing_by_camp:
                if not existing_by_camp[cid].get("is_active"):
                    supabase_admin.table("voice_agent_access").update(
                        {"is_active": True, "granted_by": granted_by}
                    ).eq("id", existing_by_camp[cid]["id"]).execute()
            else:
                supabase_admin.table("voice_agent_access").insert(
                    {
                        "company_id": company_id,
                        "campaign_id": cid,
                        "user_id": None,
                        "access_type": "company",
                        "is_active": True,
                        "granted_by": granted_by,
                    }
                ).execute()

        target_set = set(target_ids)
        for camp_id, row in existing_by_camp.items():
            if camp_id not in target_set and row.get("is_active"):
                supabase_admin.table("voice_agent_access").update({"is_active": False}).eq(
                    "id", row["id"]
                ).execute()

        return {
            "company_id": company_id,
            "allocated_count": len(target_ids),
            "campaign_ids": target_ids,
        }

    def revoke_company_allocation(self, *, company_id: str, campaign_id: str) -> Dict[str, Any]:
        try:
            supabase_admin.table("voice_agent_access").update({"is_active": False}).eq(
                "company_id", company_id
            ).eq("campaign_id", campaign_id).eq("access_type", "company").execute()
        except Exception as exc:
            _raise_access_db_error(exc, "revoke_company_allocation")
        return {"company_id": company_id, "campaign_id": campaign_id, "allocated": False}

    def set_campaign_companies(
        self,
        *,
        campaign_id: str,
        company_ids: List[str],
        granted_by: str,
    ) -> GlobalCatalogCampaignItem:
        """Assign or unassign multiple companies for a single global campaign."""
        target_company_ids = list(dict.fromkeys(str(cid).strip() for cid in company_ids if str(cid).strip()))
        not_entitled = [cid for cid in target_company_ids if not self._company_has_voice_agent_addon(cid)]
        if not_entitled:
            raise HTTPException(
                status_code=400,
                detail="Cannot assign campaign to company(s) without 'voice_agent' enabled in Company Access.",
            )

        try:
            camp_resp = (
                supabase_admin.table("outbound_campaigns")
                .select("id")
                .eq("id", campaign_id)
                .maybe_single()
                .execute()
            )
            if not camp_resp.data:
                raise HTTPException(status_code=404, detail="Campaign not found")

            existing_rows = (
                supabase_admin.table("voice_agent_access")
                .select("id, company_id, is_active")
                .eq("campaign_id", campaign_id)
                .eq("access_type", "company")
                .execute()
            ).data or []
        except HTTPException:
            raise
        except Exception as exc:
            _raise_access_db_error(exc, "set_campaign_companies")

        existing_by_comp = {str(r["company_id"]): r for r in existing_rows}

        for cid in target_company_ids:
            if cid in existing_by_comp:
                if not existing_by_comp[cid].get("is_active"):
                    supabase_admin.table("voice_agent_access").update(
                        {"is_active": True, "granted_by": granted_by}
                    ).eq("id", existing_by_comp[cid]["id"]).execute()
            else:
                supabase_admin.table("voice_agent_access").insert(
                    {
                        "company_id": cid,
                        "campaign_id": campaign_id,
                        "user_id": None,
                        "access_type": "company",
                        "is_active": True,
                        "granted_by": granted_by,
                    }
                ).execute()

        target_set = set(target_company_ids)
        for comp_id, row in existing_by_comp.items():
            if comp_id not in target_set and row.get("is_active"):
                supabase_admin.table("voice_agent_access").update({"is_active": False}).eq(
                    "id", row["id"]
                ).execute()

        for item in self.list_global_catalog():
            if item.id == campaign_id:
                return item
        raise HTTPException(status_code=404, detail="Campaign not found")

    # ------------------------------------------------------------------
    # Employee-Level Campaign Permissions
    # ------------------------------------------------------------------
    def list_company_employees_with_access(
        self, company_id: str
    ) -> List[CompanyEmployeeAccessSummary]:
        try:
            users_resp = (
                supabase_admin.table("users")
                .select("user_id, name, email, is_active")
                .eq("company_id", company_id)
                .eq("is_active", True)
                .order("name", desc=False)
                .execute()
            )
            users = users_resp.data or []
        except Exception as exc:
            _raise_access_db_error(exc, "list_company_employees_with_access.users")

        allocated_ids = self._get_company_allocated_campaign_ids(company_id)

        try:
            emp_perms = (
                supabase_admin.table("voice_agent_access")
                .select("user_id, campaign_id")
                .eq("company_id", company_id)
                .eq("access_type", "employee")
                .eq("is_active", True)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "list_company_employees_with_access.perms")

        perms_by_user: Dict[str, List[str]] = {}
        for p in emp_perms:
            uid = str(p["user_id"])
            camp_id = str(p["campaign_id"])
            if camp_id in allocated_ids:
                perms_by_user.setdefault(uid, []).append(camp_id)

        user_ids = [str(u["user_id"]) for u in users]
        roles_by_user: Dict[str, str] = {}
        if user_ids:
            try:
                role_rows = (
                    supabase_admin.table("user_role_assignments")
                    .select("user_id, is_active, role:roles(name, level)")
                    .in_("user_id", user_ids)
                    .execute()
                ).data or []
                best_level: Dict[str, int] = {}
                for rr in role_rows:
                    if rr.get("is_active") is False:
                        continue
                    uid = str(rr["user_id"])
                    role_obj = rr.get("role") or {}
                    if isinstance(role_obj, list) and role_obj:
                        role_obj = role_obj[0]
                    lvl = int((role_obj or {}).get("level") or 0)
                    if lvl >= best_level.get(uid, -1):
                        best_level[uid] = lvl
                        roles_by_user[uid] = str((role_obj or {}).get("name") or "USER")
            except Exception:
                pass

        return [
            CompanyEmployeeAccessSummary(
                user_id=str(u["user_id"]),
                name=str(u.get("name") or u.get("email") or "User"),
                email=u.get("email"),
                role=roles_by_user.get(str(u["user_id"]), "USER"),
                is_active=bool(u.get("is_active", True)),
                assigned_campaign_count=len(perms_by_user.get(str(u["user_id"]), [])),
                assigned_campaign_ids=perms_by_user.get(str(u["user_id"]), []),
            )
            for u in users
        ]

    def get_employee_campaigns(
        self, *, company_id: str, user_id: str
    ) -> List[EmployeeCampaignAccessItem]:
        allocated_ids = self._get_company_allocated_campaign_ids(company_id)
        if not allocated_ids:
            return []

        try:
            camps = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .in_("id", list(allocated_ids))
                .eq("is_active", True)
                .order("campaign_name", desc=False)
                .execute()
            ).data or []

            emp_rows = (
                supabase_admin.table("voice_agent_access")
                .select("campaign_id")
                .eq("company_id", company_id)
                .eq("user_id", user_id)
                .eq("access_type", "employee")
                .eq("is_active", True)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "get_employee_campaigns")

        assigned_set = {str(r["campaign_id"]) for r in emp_rows}
        agent_names = self._get_agent_name_map()

        return [
            EmployeeCampaignAccessItem(
                id=str(c["id"]),
                sarvam_campaign_id=str(c.get("sarvam_campaign_id") or ""),
                campaign_name=str(c.get("campaign_name") or "Untitled Campaign"),
                description=c.get("description"),
                campaign_status=str(c.get("campaign_status") or "unknown"),
                agent_name=agent_names.get(str(c.get("outbound_agent_id") or "")),
                assigned=str(c["id"]) in assigned_set,
            )
            for c in camps
        ]

    def set_employee_campaigns(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_ids: List[str],
        granted_by: str,
    ) -> Dict[str, Any]:
        # Verify user belongs to company and is active
        u_resp = (
            supabase_admin.table("users")
            .select("user_id, company_id, is_active")
            .eq("user_id", user_id)
            .maybe_single()
            .execute()
        )
        if not u_resp.data or str(u_resp.data.get("company_id")) != str(company_id):
            raise HTTPException(status_code=404, detail="Employee not found in this company.")
        if u_resp.data.get("is_active") is False:
            raise HTTPException(status_code=400, detail="Cannot assign campaigns to an inactive employee.")

        target_ids = list(dict.fromkeys(str(cid).strip() for cid in campaign_ids if str(cid).strip()))
        allocated_ids = self._get_company_allocated_campaign_ids(company_id)
        invalid_ids = [cid for cid in target_ids if cid not in allocated_ids]
        if invalid_ids:
            raise HTTPException(
                status_code=400,
                detail=f"Campaign(s) {invalid_ids} are not allocated to this company.",
            )

        try:
            existing_rows = (
                supabase_admin.table("voice_agent_access")
                .select("id, campaign_id, is_active")
                .eq("company_id", company_id)
                .eq("user_id", user_id)
                .eq("access_type", "employee")
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "set_employee_campaigns")

        existing_by_camp = {str(r["campaign_id"]): r for r in existing_rows}

        for cid in target_ids:
            if cid in existing_by_camp:
                if not existing_by_camp[cid].get("is_active"):
                    supabase_admin.table("voice_agent_access").update(
                        {"is_active": True, "granted_by": granted_by}
                    ).eq("id", existing_by_camp[cid]["id"]).execute()
            else:
                supabase_admin.table("voice_agent_access").insert(
                    {
                        "company_id": company_id,
                        "campaign_id": cid,
                        "user_id": user_id,
                        "access_type": "employee",
                        "is_active": True,
                        "granted_by": granted_by,
                    }
                ).execute()

        target_set = set(target_ids)
        for camp_id, row in existing_by_camp.items():
            if camp_id not in target_set and row.get("is_active"):
                supabase_admin.table("voice_agent_access").update({"is_active": False}).eq(
                    "id", row["id"]
                ).execute()

        return {
            "company_id": company_id,
            "user_id": user_id,
            "assigned_count": len(target_ids),
            "campaign_ids": target_ids,
        }

    # ------------------------------------------------------------------
    # Centralized Permission Resolution (Company ∩ Employee)
    # ------------------------------------------------------------------
    def resolve_user_campaign_rows(self, *, company_id: str, user_id: str) -> List[Dict[str, Any]]:
        """Return only active outbound_campaigns where:
        1. User is active and belongs to company_id.
        2. Company has 'voice_agent' addon enabled.
        3. Campaign is allocated to company_id (access_type='company', is_active=True).
        4. Campaign is explicitly granted to user_id (access_type='employee', is_active=True).
        5. Campaign itself is active (is_active=True, catalog_status='active').
        """
        if not self._company_has_voice_agent_addon(company_id):
            return []

        user_resp = (
            supabase_admin.table("users")
            .select("user_id, company_id, is_active")
            .eq("user_id", user_id)
            .maybe_single()
            .execute()
        )
        if not user_resp.data:
            return []
        if user_resp.data.get("is_active") is False:
            return []
        if str(user_resp.data.get("company_id")) != str(company_id):
            return []

        company_allocated = self._get_company_allocated_campaign_ids(company_id)
        if not company_allocated:
            return []

        try:
            emp_rows = (
                supabase_admin.table("voice_agent_access")
                .select("campaign_id")
                .eq("company_id", company_id)
                .eq("user_id", user_id)
                .eq("access_type", "employee")
                .eq("is_active", True)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "resolve_user_campaign_rows.emp")

        employee_granted = {str(r["campaign_id"]) for r in emp_rows}
        # If explicit per-user grants exist, restrict to the intersection;
        # otherwise all active users in the company inherit company-allocated campaigns.
        effective_ids = list(company_allocated & employee_granted) if employee_granted else list(company_allocated)
        if not effective_ids:
            return []

        try:
            camps = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .in_("id", effective_ids)
                .eq("is_active", True)
                .order("updated_at", desc=True)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "resolve_user_campaign_rows.campaigns")

        return [
            c for c in camps if str(c.get("catalog_status") or "active") == "active"
        ]

    def verify_user_campaign_access(
        self, *, company_id: str, user_id: str, campaign_id: str
    ) -> Dict[str, Any]:
        rows = self.resolve_user_campaign_rows(company_id=company_id, user_id=user_id)
        for row in rows:
            if str(row["id"]) == campaign_id or str(row.get("sarvam_campaign_id")) == campaign_id:
                return row
        raise HTTPException(
            status_code=403,
            detail="You do not have permission to access this outbound voice campaign.",
        )

    def resolve_developer_campaign_rows(
        self, *, filter_company_id: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Return deduplicated active campaigns across all companies or filtered to one company (developer only)."""
        try:
            camps = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .eq("is_active", True)
                .order("updated_at", desc=True)
                .execute()
            ).data or []
        except Exception as exc:
            _raise_access_db_error(exc, "resolve_developer_campaign_rows.campaigns")

        deduped: Dict[tuple[str, str], Dict[str, Any]] = {}
        row_id_to_key: Dict[str, tuple[str, str]] = {}
        for c in camps:
            if str(c.get("catalog_status") or "active") != "active":
                continue
            key = (str(c.get("provider") or "sarvam"), str(c.get("sarvam_campaign_id") or c["id"]))
            row_id_to_key[str(c["id"])] = key
            existing = deduped.get(key)
            if existing is None:
                deduped[key] = c
            else:
                e_score = (1 if existing.get("is_global") else 0, 1 if existing.get("company_id") is None else 0)
                n_score = (1 if c.get("is_global") else 0, 1 if c.get("company_id") is None else 0)
                if n_score > e_score:
                    deduped[key] = c

        if not filter_company_id or filter_company_id.lower() == "all":
            return list(deduped.values())

        allocated_ids = self._get_company_allocated_campaign_ids(filter_company_id)
        allowed_keys = {row_id_to_key[cid] for cid in allocated_ids if cid in row_id_to_key}
        return [row for key, row in deduped.items() if key in allowed_keys]

    def verify_developer_campaign_access(self, *, campaign_id: str) -> Dict[str, Any]:
        for row in self.resolve_developer_campaign_rows(filter_company_id=None):
            if str(row["id"]) == campaign_id or str(row.get("sarvam_campaign_id")) == campaign_id:
                return row
        raise HTTPException(status_code=404, detail="Outbound campaign not found")
