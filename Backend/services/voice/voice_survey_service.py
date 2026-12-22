from __future__ import annotations

from datetime import date, datetime, timezone
import io
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import uuid4

from fastapi import HTTPException
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill, Protection
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, Field

from utils.supabase_client import supabase_admin
from .sanitizer import mask_phone_number, sanitize_provider_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .voice_access_service import VoiceAccessService

logger = logging.getLogger(__name__)

_E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")
_ELIGIBLE_COHORT_STATUSES = frozenset({"active", "scheduled", "paused", "running", "draft"})
_INELIGIBLE_COHORT_STATUSES = frozenset({"cancelled", "ended", "completed", "archived"})
_COHORT_CHUNK_SIZE = 1000
_EXECUTE_COOLDOWN_SECONDS = 10.0
_MAX_EXCEL_FILE_BYTES = 10 * 1024 * 1024  # 10 MB
_MAX_EXCEL_ROWS = 10000
_ALLOWED_VARIABLE_TYPES = frozenset({"text", "number", "select", "boolean", "date"})
_ALLOWED_XLSX_MIME_TYPES = frozenset(
    {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
        "",
    }
)
_LUCID_DEFAULT_KEYS = frozenset(
    {
        "name",
        "employee_name",
        "email",
        "phone",
        "department",
        "department_name",
        "department_id",
        "sub_department",
        "sub_department_name",
        "lucid_user_id",
        "user_id",
        "employee_id",
        "company_id",
        "manager_id",
    }
)
_recent_survey_requests: Dict[str, float] = {}


def parse_campaign_variable_definitions(agent_row: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Normalize campaign variable definitions from outbound_agents.agent_config."""
    if not agent_row or not isinstance(agent_row.get("agent_config"), dict):
        return []
    cfg = agent_row["agent_config"]
    raw_vars: Any = None
    for key in ("app_variables", "input_variables", "variables", "user_variables"):
        if cfg.get(key) is not None:
            raw_vars = cfg[key]
            break
    if not raw_vars:
        return []

    definitions: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()

    def _add_item(
        *,
        key: str,
        label: Optional[str] = None,
        var_type: str = "text",
        required: bool = False,
        source: Optional[str] = None,
        options: Optional[List[str]] = None,
        lucid_field: Optional[str] = None,
    ) -> None:
        clean_key = key.strip()
        if not clean_key or clean_key in seen_keys:
            return
        seen_keys.add(clean_key)
        norm_type = str(var_type or "text").strip().lower()
        if norm_type not in _ALLOWED_VARIABLE_TYPES:
            norm_type = "text"
        norm_source = str(source or "").strip().lower()
        if norm_source not in ("lucid", "excel"):
            norm_source = "lucid"
        clean_options = [str(o).strip() for o in (options or []) if str(o).strip()] if norm_type == "select" else None
        entry: Dict[str, Any] = {
            "key": clean_key,
            "label": str(label or clean_key.replace("_", " ").title()).strip(),
            "type": norm_type,
            "required": bool(required),
            "source": norm_source,
        }
        if clean_options:
            entry["options"] = clean_options
        if lucid_field:
            entry["lucid_field"] = str(lucid_field).strip()
        definitions.append(entry)

    if isinstance(raw_vars, dict):
        for k, meta in raw_vars.items():
            if isinstance(meta, dict):
                _add_item(
                    key=str(meta.get("key") or meta.get("name") or k),
                    label=meta.get("label"),
                    var_type=str(meta.get("type") or "text"),
                    required=bool(meta.get("required", False)),
                    source=meta.get("source"),
                    options=meta.get("options") if isinstance(meta.get("options"), list) else None,
                    lucid_field=meta.get("lucid_field"),
                )
            else:
                _add_item(key=str(k), var_type=str(meta) if isinstance(meta, str) else "text")
    elif isinstance(raw_vars, list):
        for item in raw_vars:
            if isinstance(item, str):
                _add_item(key=item)
            elif isinstance(item, dict):
                k = str(item.get("key") or item.get("name") or "").strip()
                if k:
                    _add_item(
                        key=k,
                        label=item.get("label"),
                        var_type=str(item.get("type") or "text"),
                        required=bool(item.get("required", False)),
                        source=item.get("source"),
                        options=item.get("options") if isinstance(item.get("options"), list) else None,
                        lucid_field=item.get("lucid_field"),
                    )
    return definitions


def _resolve_lucid_field_value(
    key: str,
    target: Dict[str, Any],
    company_id: str,
    lucid_field: Optional[str] = None,
) -> Optional[str]:
    """Resolve a Lucid-sourced variable from the DB-verified employee record."""
    lookup = (lucid_field or key).strip().lower()
    mapping: Dict[str, Optional[str]] = {
        "name": target.get("name"),
        "employee_name": target.get("name"),
        "email": target.get("email"),
        "phone": target.get("phone"),
        "user_phone_number": target.get("phone"),
        "department": target.get("department_name"),
        "department_name": target.get("department_name"),
        "department_id": target.get("department_id"),
        "sub_department": target.get("sub_department_name"),
        "sub_department_name": target.get("sub_department_name"),
        "lucid_user_id": target.get("user_id"),
        "user_id": target.get("user_id"),
        "employee_id": target.get("user_id"),
        "company_id": company_id,
        "manager_id": target.get("manager_id"),
    }
    val = mapping.get(lookup)
    return str(val).strip() if val is not None and str(val).strip() else None


def _validate_excel_cell_value(var_def: Dict[str, Any], raw_val: Any) -> Tuple[Optional[str], Optional[str]]:
    """Validate and normalize a single Excel supplementary variable cell."""
    key_label = var_def.get("label") or var_def["key"]
    var_type = var_def.get("type", "text")
    required = bool(var_def.get("required"))

    if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
        if required:
            return None, f"Missing required field: {key_label}"
        return None, None

    if var_type == "number":
        if isinstance(raw_val, bool):
            return None, f"Invalid number for {key_label}"
        try:
            num = float(raw_val) if not isinstance(raw_val, (int, float)) else raw_val
            if isinstance(num, float) and num.is_integer():
                return str(int(num)), None
            return str(num), None
        except (TypeError, ValueError):
            return None, f"Invalid number for {key_label}"

    if var_type == "boolean":
        if isinstance(raw_val, bool):
            return ("true" if raw_val else "false"), None
        s = str(raw_val).strip().lower()
        if s in ("true", "yes", "1"):
            return "true", None
        if s in ("false", "no", "0"):
            return "false", None
        return None, f"Invalid boolean for {key_label} (expected true/false or yes/no)"

    if var_type == "date":
        if isinstance(raw_val, datetime):
            return raw_val.date().isoformat(), None
        if isinstance(raw_val, date):
            return raw_val.isoformat(), None
        s = str(raw_val).strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y"):
            try:
                return datetime.strptime(s, fmt).date().isoformat(), None
            except ValueError:
                continue
        return None, f"Invalid date for {key_label} (expected YYYY-MM-DD)"

    if var_type == "select":
        s = str(raw_val).strip()
        options = var_def.get("options") or []
        by_lower = {o.lower(): o for o in options}
        if s.lower() not in by_lower:
            return None, f"Invalid option '{s}' for {key_label} (allowed: {', '.join(options)})"
        return by_lower[s.lower()], None

    return str(raw_val).strip(), None


def normalize_phone_e164(raw: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Normalize 10-digit Indian or E.164 phone numbers; return (normalized, error_reason)."""
    if not raw or not str(raw).strip():
        return None, "Missing phone number"
    cleaned = re.sub(r"[\s\-()]+", "", str(raw).strip())
    if re.fullmatch(r"\d{10}", cleaned):
        cleaned = f"+91{cleaned}"
    elif re.fullmatch(r"91\d{10}", cleaned):
        cleaned = f"+{cleaned}"
    if not _E164_RE.match(cleaned):
        return None, "Invalid phone number (expected 10-digit or E.164 format)"
    return cleaned, None


class SurveyExecuteRequest(BaseModel):
    company_id: str = Field(..., min_length=1)
    campaign_id: str = Field(..., min_length=1, description="Lucid outbound_campaigns.id UUID")
    employee_ids: List[str] = Field(..., min_length=1, max_length=10000)
    department_id: Optional[str] = Field(default=None)
    batch_name: Optional[str] = Field(default=None, max_length=200)
    client_request_id: Optional[str] = Field(default=None, max_length=128)


class VoiceSurveyService:
    """Backend service for Voice Survey employee selection, cohort dispatch, and results."""

    def __init__(
        self,
        sarvam_service: Optional[SarvamService] = None,
        access_service: Optional[VoiceAccessService] = None,
    ) -> None:
        self.sarvam = sarvam_service or SarvamService()
        self.access_service = access_service or VoiceAccessService()

    # ------------------------------------------------------------------
    # Scope helpers (do NOT rely on unscoped check_user_permission alone)
    # ------------------------------------------------------------------
    def _get_manager_scope(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
    ) -> Tuple[bool, Set[str]]:
        """Return (has_company_wide_access, authorized_department_ids)."""
        if is_super_admin or is_company_admin:
            return True, set()

        now_iso = datetime.now(timezone.utc).isoformat()
        dept_ids: Set[str] = set()
        try:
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
                role_name = str((role_node or {}).get("name") or "").strip().upper()
                scope_type = str(row.get("scope_type") or "").strip().upper()
                scope_id = str(row.get("scope_id") or "").strip()
                if scope_type == "COMPANY" and scope_id == company_id and role_name in ("ADMIN", "CEO", "SUPER_ADMIN", "DEVELOPER"):
                    return True, set()
                if scope_type == "DEPARTMENT" and scope_id and role_name in ("MANAGER", "ADMIN", "CEO"):
                    dept_ids.add(scope_id)
        except Exception as exc:
            logger.warning("Failed to resolve manager scope for user_id=%s: %s", user_id, exc)

        # Verify department IDs belong to company_id
        if dept_ids:
            try:
                f_resp = (
                    supabase_admin.table("function")
                    .select("function_id, company_id")
                    .in_("function_id", list(dept_ids))
                    .execute()
                )
                dept_ids = {
                    str(f["function_id"])
                    for f in (f_resp.data or [])
                    if f.get("company_id") in (company_id, None)
                }
            except Exception:
                dept_ids = set()

        return False, dept_ids

    @staticmethod
    def _extract_agent_input_variable_names(agent_row: Optional[Dict[str, Any]]) -> Optional[Set[str]]:
        """Extract configured input variable names from outbound_agents.agent_config if declared."""
        defs = parse_campaign_variable_definitions(agent_row)
        return {d["key"] for d in defs} if defs else None

    @staticmethod
    def _assert_can_initiate_calls(*, is_super_admin: bool, is_developer: bool = False) -> None:
        """Enforce that Super Admin cannot initiate outbound calls (Developer follows platform permissions)."""
        if is_super_admin and not is_developer:
            raise HTTPException(
                status_code=403,
                detail="Forbidden: Super Admin accounts cannot initiate outbound calls.",
            )

    @staticmethod
    def _is_employee_in_scope(
        emp_row: Dict[str, Any],
        *,
        user_id: str,
        company_wide: bool,
        auth_dept_ids: Set[str],
    ) -> bool:
        """Check whether an employee is within the caller's authorized scope (self, direct report, or dept)."""
        if company_wide:
            return True
        if str(emp_row.get("user_id") or "") == user_id:
            return True
        if str(emp_row.get("manager_id") or "") == user_id:
            return True
        dept_id = emp_row.get("function_id")
        return bool(dept_id and str(dept_id) in auth_dept_ids)

    def _verify_campaign_for_company(
        self,
        *,
        company_id: str,
        campaign_id: str,
        user_id: str,
        is_developer: bool,
        is_company_admin: bool,
    ) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], List[Dict[str, Any]]]:
        """Load campaign, verify company & employee-level voice_agent_access, and return (camp, agent, var_defs)."""
        camp_resp = (
            supabase_admin.table("outbound_campaigns")
            .select("*")
            .eq("id", campaign_id)
            .eq("is_active", True)
            .maybe_single()
            .execute()
        )
        camp = camp_resp.data if camp_resp else None
        if not camp:
            raise HTTPException(status_code=404, detail="Selected campaign not found.")

        if not is_developer:
            comp_acc = (
                supabase_admin.table("voice_agent_access")
                .select("id")
                .eq("company_id", company_id)
                .eq("campaign_id", str(camp["id"]))
                .eq("access_type", "company")
                .eq("is_active", True)
                .maybe_single()
                .execute()
            )
            if not (comp_acc and comp_acc.data):
                raise HTTPException(status_code=403, detail="Campaign is not assigned to this company.")

            if not is_company_admin:
                emp_acc_rows = (
                    supabase_admin.table("voice_agent_access")
                    .select("user_id, is_active")
                    .eq("company_id", company_id)
                    .eq("campaign_id", str(camp["id"]))
                    .eq("access_type", "employee")
                    .execute()
                    .data
                    or []
                )
                if emp_acc_rows:
                    allowed_emp = any(
                        str(r.get("user_id") or "") == user_id and r.get("is_active") is True
                        for r in emp_acc_rows
                    )
                    if not allowed_emp:
                        raise HTTPException(
                            status_code=403,
                            detail="Forbidden: you do not have employee-level access to this campaign.",
                        )

        agent_row: Optional[Dict[str, Any]] = None
        if camp.get("outbound_agent_id"):
            a_resp = (
                supabase_admin.table("outbound_agents")
                .select("id, external_agent_name, agent_config")
                .eq("id", str(camp["outbound_agent_id"]))
                .maybe_single()
                .execute()
            )
            agent_row = a_resp.data if a_resp else None

        var_defs = parse_campaign_variable_definitions(agent_row)
        return camp, agent_row, var_defs

    @staticmethod
    def _build_app_variables(
        var_defs: List[Dict[str, Any]],
        target: Dict[str, Any],
        company_id: str,
        excel_vars: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        """Construct Sarvam app_variables dynamically from variable definitions, Lucid DB, and validated Excel."""
        if not var_defs:
            return {}
        app_vars: Dict[str, str] = {}
        excel_map = excel_vars or {}
        for vd in var_defs:
            key = vd["key"]
            if vd["source"] == "excel":
                val = excel_map.get(key)
                if val is not None and str(val).strip():
                    app_vars[key] = str(val).strip()
            else:
                val = _resolve_lucid_field_value(key, target, company_id, vd.get("lucid_field"))
                if val is not None:
                    app_vars[key] = val
        return app_vars

    # ------------------------------------------------------------------
    # 1. Company Employees
    # ------------------------------------------------------------------
    def list_company_employees(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        department_id: Optional[str] = None,
        search: Optional[str] = None,
    ) -> Dict[str, Any]:
        company_wide, auth_dept_ids = self._get_manager_scope(
            company_id=company_id,
            user_id=user_id,
            is_super_admin=is_super_admin,
            is_company_admin=is_company_admin,
        )

        if department_id and not company_wide and department_id not in auth_dept_ids:
            # Check if manager has direct reports in this department
            direct_in_dept = (
                supabase_admin.table("users")
                .select("user_id")
                .eq("company_id", company_id)
                .eq("manager_id", user_id)
                .eq("function_id", department_id)
                .eq("is_active", True)
                .limit(1)
                .execute()
            )
            if not (direct_in_dept.data or []):
                raise HTTPException(status_code=403, detail="Forbidden: department outside manager scope.")

        q = (
            supabase_admin.table("users")
            .select(
                "user_id, name, email, phone, company_id, function_id, sub_function_id, manager_id, is_active, "
                "function:function(function_id, function_name), "
                "sub_function:sub_function(sub_function_id, sub_function_name)"
            )
            .eq("company_id", company_id)
            .eq("is_active", True)
            .order("name")
        )
        if department_id:
            q = q.eq("function_id", department_id)

        users_rows = q.execute().data or []
        if not company_wide:
            users_rows = [
                u
                for u in users_rows
                if self._is_employee_in_scope(
                    u, user_id=user_id, company_wide=False, auth_dept_ids=auth_dept_ids
                )
            ]

        # Resolve manager names & latest call status
        manager_ids = {str(u["manager_id"]) for u in users_rows if u.get("manager_id")}
        manager_names: Dict[str, str] = {}
        if manager_ids:
            m_resp = (
                supabase_admin.table("users")
                .select("user_id, name")
                .in_("user_id", list(manager_ids))
                .execute()
            )
            manager_names = {str(m["user_id"]): str(m.get("name") or "") for m in (m_resp.data or [])}

        latest_status_by_user: Dict[str, str] = {}
        try:
            ex_resp = (
                supabase_admin.table("voiceagent_call_executions")
                .select("employee_user_id, completion_status, connectivity_status")
                .eq("company_id", company_id)
                .eq("is_latest_attempt", True)
                .execute()
            )
            for ex in ex_resp.data or []:
                uid = str(ex.get("employee_user_id") or "")
                if uid:
                    latest_status_by_user[uid] = str(
                        ex.get("connectivity_status") or ex.get("completion_status") or "queued"
                    )
        except Exception:
            pass

        items: List[Dict[str, Any]] = []
        departments_map: Dict[str, str] = {}
        q_lower = (search or "").strip().lower()

        for u in users_rows:
            uid = str(u["user_id"])
            name = str(u.get("name") or u.get("email") or uid)
            raw_phone = u.get("phone")
            norm_phone, phone_err = normalize_phone_e164(raw_phone)
            fn_obj = u.get("function") if isinstance(u.get("function"), dict) else {}
            sub_obj = u.get("sub_function") if isinstance(u.get("sub_function"), dict) else {}
            dept_id = str(u.get("function_id") or "") or None
            dept_name = str(fn_obj.get("function_name") or "") or None
            if dept_id and dept_name:
                departments_map[dept_id] = dept_name

            if q_lower:
                haystack = f"{name} {uid} {raw_phone or ''} {u.get('email') or ''}".lower()
                if q_lower not in haystack:
                    continue

            items.append(
                {
                    "user_id": uid,
                    "name": name,
                    "email": u.get("email"),
                    "phone": raw_phone,
                    "normalized_phone": norm_phone,
                    "masked_phone": mask_phone_number(str(raw_phone or "")),
                    "phone_valid": norm_phone is not None,
                    "phone_error": phone_err,
                    "contactable": norm_phone is not None,
                    "department_id": dept_id,
                    "department_name": dept_name,
                    "sub_department_id": str(u.get("sub_function_id") or "") or None,
                    "sub_department_name": str(sub_obj.get("sub_function_name") or "") or None,
                    "manager_id": str(u.get("manager_id") or "") or None,
                    "manager_name": manager_names.get(str(u.get("manager_id") or "")) if u.get("manager_id") else None,
                    "latest_call_status": latest_status_by_user.get(uid),
                }
            )

        return {
            "company_id": company_id,
            "items": items,
            "total": len(items),
            "departments": [
                {"department_id": k, "department_name": v}
                for k, v in sorted(departments_map.items(), key=lambda x: x[1])
            ],
        }

    # ------------------------------------------------------------------
    # 2. Eligible Campaigns for Company
    # ------------------------------------------------------------------
    def list_company_campaigns(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
    ) -> Dict[str, Any]:
        if is_super_admin:
            rows = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .eq("is_active", True)
                .order("updated_at", desc=True)
                .execute()
                .data
                or []
            )
        else:
            acc_rows = (
                supabase_admin.table("voice_agent_access")
                .select("campaign_id")
                .eq("company_id", company_id)
                .eq("access_type", "company")
                .eq("is_active", True)
                .execute()
                .data
                or []
            )
            camp_ids = [str(r["campaign_id"]) for r in acc_rows if r.get("campaign_id")]
            if not camp_ids:
                return {"company_id": company_id, "items": [], "total": 0}
            rows = (
                supabase_admin.table("outbound_campaigns")
                .select("*")
                .in_("id", camp_ids)
                .eq("is_active", True)
                .order("updated_at", desc=True)
                .execute()
                .data
                or []
            )

        agent_ids = {str(r["outbound_agent_id"]) for r in rows if r.get("outbound_agent_id")}
        agents_by_id: Dict[str, Dict[str, Any]] = {}
        if agent_ids:
            a_rows = (
                supabase_admin.table("outbound_agents")
                .select("id, external_agent_id, external_agent_name, agent_config")
                .in_("id", list(agent_ids))
                .execute()
                .data
                or []
            )
            agents_by_id = {str(a["id"]): a for a in a_rows}

        items: List[Dict[str, Any]] = []
        for r in rows:
            status = str(r.get("campaign_status") or "unknown").lower()
            eligible = status not in _INELIGIBLE_COHORT_STATUSES and bool(r.get("sarvam_campaign_id"))
            agent = agents_by_id.get(str(r.get("outbound_agent_id") or ""))
            var_defs = parse_campaign_variable_definitions(agent)
            requires_excel = any(v["source"] == "excel" for v in var_defs)
            items.append(
                {
                    "id": str(r["id"]),
                    "sarvam_campaign_id": r.get("sarvam_campaign_id"),
                    "campaign_name": r.get("campaign_name"),
                    "description": r.get("description"),
                    "campaign_status": status,
                    "eligible_for_cohort_streaming": eligible,
                    "agent_name": agent.get("external_agent_name") if agent else None,
                    "sarvam_agent_id": r.get("sarvam_agent_id"),
                    "configured_input_variables": sorted(v["key"] for v in var_defs),
                    "variable_definitions": var_defs,
                    "requires_excel": requires_excel,
                }
            )
        return {"company_id": company_id, "items": items, "total": len(items)}

    # ------------------------------------------------------------------
    # 3. Execute Voice Survey (Batch + Executions + Sarvam Cohort Stream)
    # ------------------------------------------------------------------
    async def execute_survey(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        is_developer: bool = False,
        req: SurveyExecuteRequest,
    ) -> Dict[str, Any]:
        self._assert_can_initiate_calls(is_super_admin=is_super_admin, is_developer=is_developer)
        if req.company_id != company_id and not is_developer:
            raise HTTPException(status_code=403, detail="Forbidden: cross-company execution denied.")
        target_company_id = req.company_id if is_developer else company_id

        # Duplicate submission guard
        dedupe_key = req.client_request_id or f"{target_company_id}:{user_id}:{req.campaign_id}"
        import time
        now_m = time.monotonic()
        if dedupe_key in _recent_survey_requests and (now_m - _recent_survey_requests[dedupe_key]) < _EXECUTE_COOLDOWN_SECONDS:
            raise HTTPException(
                status_code=429,
                detail="Duplicate or rapid submission detected. Please wait before re-submitting.",
            )
        _recent_survey_requests[dedupe_key] = now_m

        camp, _agent_row, var_defs = self._verify_campaign_for_company(
            company_id=target_company_id,
            campaign_id=req.campaign_id,
            user_id=user_id,
            is_developer=is_developer,
            is_company_admin=is_company_admin,
        )

        camp_status = str(camp.get("campaign_status") or "unknown").lower()
        sarvam_campaign_id = str(camp.get("sarvam_campaign_id") or "").strip()
        if not sarvam_campaign_id or camp_status in _INELIGIBLE_COHORT_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Campaign '{camp.get('campaign_name')}' (status={camp_status}) is not eligible for cohort streaming.",
            )

        # Resolve & authorize selected employees
        company_wide, auth_dept_ids = self._get_manager_scope(
            company_id=target_company_id,
            user_id=user_id,
            is_super_admin=is_developer,
            is_company_admin=is_company_admin,
        )
        unique_emp_ids = list(dict.fromkeys(str(eid).strip() for eid in req.employee_ids if str(eid).strip()))
        u_resp = (
            supabase_admin.table("users")
            .select(
                "user_id, name, email, phone, company_id, function_id, sub_function_id, manager_id, is_active, "
                "function:function(function_name), sub_function:sub_function(sub_function_name)"
            )
            .in_("user_id", unique_emp_ids)
            .execute()
        )
        users_by_id = {str(u["user_id"]): u for u in (u_resp.data or [])}

        valid_targets: List[Dict[str, Any]] = []
        invalid_rows: List[Dict[str, Any]] = []
        for eid in unique_emp_ids:
            u = users_by_id.get(eid)
            if not u or str(u.get("company_id") or "") != target_company_id:
                invalid_rows.append({"employee_id": eid, "reason": "Employee not found in company"})
                continue
            if u.get("is_active") is False:
                invalid_rows.append({"employee_id": eid, "name": u.get("name"), "reason": "Employee is inactive"})
                continue
            if not self._is_employee_in_scope(
                u, user_id=user_id, company_wide=company_wide, auth_dept_ids=auth_dept_ids
            ):
                invalid_rows.append({"employee_id": eid, "name": u.get("name"), "reason": "Employee outside manager scope"})
                continue
            norm_phone, phone_err = normalize_phone_e164(u.get("phone"))
            if not norm_phone:
                invalid_rows.append({"employee_id": eid, "name": u.get("name"), "reason": phone_err or "Invalid phone"})
                continue
            fn_obj = u.get("function") if isinstance(u.get("function"), dict) else {}
            sub_obj = u.get("sub_function") if isinstance(u.get("sub_function"), dict) else {}
            target_info = {
                "user_id": eid,
                "name": str(u.get("name") or "Employee"),
                "email": u.get("email"),
                "phone": norm_phone,
                "department_id": str(u["function_id"]) if u.get("function_id") else None,
                "department_name": str(fn_obj.get("function_name") or "") or None,
                "sub_department_name": str(sub_obj.get("sub_function_name") or "") or None,
                "manager_id": str(u["manager_id"]) if u.get("manager_id") else None,
            }
            target_info["app_variables"] = self._build_app_variables(var_defs, target_info, target_company_id)
            valid_targets.append(target_info)

        if not valid_targets:
            raise HTTPException(
                status_code=400,
                detail="No contactable employees selected. Check phone numbers and authorization scope.",
            )

        batch_name = (req.batch_name or "").strip() or (
            f"{camp.get('campaign_name') or 'Voice Survey'} {datetime.now(timezone.utc).strftime('%Y-%m-%d %H%M')}"
        )
        source_type = "department" if req.department_id else "manual_bulk"

        return await self._persist_and_submit_batch(
            target_company_id=target_company_id,
            user_id=user_id,
            camp=camp,
            sarvam_campaign_id=sarvam_campaign_id,
            source_type=source_type,
            department_id=req.department_id,
            batch_name=batch_name,
            original_filename=None,
            total_rows=len(unique_emp_ids),
            valid_targets=valid_targets,
            invalid_rows=invalid_rows,
        )

    async def _persist_and_submit_batch(
        self,
        *,
        target_company_id: str,
        user_id: str,
        camp: Dict[str, Any],
        sarvam_campaign_id: str,
        source_type: str,
        department_id: Optional[str],
        batch_name: str,
        original_filename: Optional[str],
        total_rows: int,
        valid_targets: List[Dict[str, Any]],
        invalid_rows: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Persist batch + execution rows and stream valid targets to Sarvam in chunks of <= 1000."""
        batch_insert = (
            supabase_admin.table("voiceagent_survey_batches")
            .insert(
                {
                    "company_id": target_company_id,
                    "outbound_campaign_id": str(camp["id"]),
                    "created_by_user_id": user_id,
                    "source_type": source_type,
                    "department_id": department_id,
                    "batch_name": batch_name,
                    "original_filename": original_filename,
                    "total_rows": total_rows,
                    "valid_rows": len(valid_targets),
                    "invalid_rows_count": len(invalid_rows),
                    "invalid_rows": invalid_rows,
                    "status": "pending",
                }
            )
            .execute()
        )
        batch_row = (batch_insert.data or [{}])[0]
        batch_id = str(batch_row["id"])

        execution_rows_to_insert: List[Dict[str, Any]] = []
        for t in valid_targets:
            exec_id = str(uuid4())
            user_identifier = f"lucid-call-{exec_id}"
            app_vars = t.get("app_variables") or {}
            execution_rows_to_insert.append(
                {
                    "id": exec_id,
                    "company_id": target_company_id,
                    "outbound_campaign_id": str(camp["id"]),
                    "sarvam_campaign_id": sarvam_campaign_id,
                    "batch_id": batch_id,
                    "employee_user_id": t["user_id"],
                    "department_id": t["department_id"],
                    "department_name_snapshot": t["department_name"],
                    "initiated_by_user_id": user_id,
                    "recipient_name": t["name"],
                    "recipient_phone": t["phone"],
                    "user_identifier": user_identifier,
                    "call_mode": "campaign_cohort",
                    "retry_attempt": 0,
                    "is_latest_attempt": True,
                    "completion_status": "queued",
                    "initial_agent_variables": app_vars or None,
                }
            )

        supabase_admin.table("voiceagent_call_executions").insert(execution_rows_to_insert).execute()

        cohort_ids: List[str] = []
        accepted_count = 0
        failed_count = 0
        chunk_errors: List[str] = []

        for idx in range(0, len(execution_rows_to_insert), _COHORT_CHUNK_SIZE):
            chunk = execution_rows_to_insert[idx : idx + _COHORT_CHUNK_SIZE]
            chunk_name = (
                batch_name
                if len(execution_rows_to_insert) <= _COHORT_CHUNK_SIZE
                else f"{batch_name} (Part {idx // _COHORT_CHUNK_SIZE + 1})"
            )
            sarvam_users = []
            exec_id_by_ident: Dict[str, str] = {}
            for ex in chunk:
                exec_id_by_ident[ex["user_identifier"]] = ex["id"]
                u_entry: Dict[str, Any] = {
                    "user_phone_number": ex["recipient_phone"],
                    "user_identifier": ex["user_identifier"],
                }
                if ex.get("initial_agent_variables"):
                    u_entry["app_variables"] = ex["initial_agent_variables"]
                sarvam_users.append(u_entry)

            chunk_exec_ids = [ex["id"] for ex in chunk]
            try:
                res = await self.sarvam.stream_cohort_users(
                    campaign_id=sarvam_campaign_id,
                    name=chunk_name,
                    users=sarvam_users,
                )
                cid = str(res.get("cohort_id") or res.get("id") or "").strip() or None
                if cid:
                    cohort_ids.append(cid)
                    supabase_admin.table("voiceagent_call_executions").update(
                        {"cohort_id": cid}
                    ).in_("id", chunk_exec_ids).execute()

                # Parse provider-level partial rejections returned inside 200 OK responses
                user_results = self.sarvam._build_cohort_user_results(sarvam_users, res)
                chunk_rejected = 0
                for ur in user_results:
                    if ur.get("status") == "rejected":
                        chunk_rejected += 1
                        rej_exec_id = exec_id_by_ident.get(str(ur.get("user_identifier") or ""))
                        if rej_exec_id:
                            supabase_admin.table("voiceagent_call_executions").update(
                                {
                                    "completion_status": "failed",
                                    "failure_reason": str(ur.get("reason") or "Rejected by provider")[:500],
                                }
                            ).eq("id", rej_exec_id).execute()

                accepted_count += len(chunk) - chunk_rejected
                failed_count += chunk_rejected

                try:
                    supabase_admin.table("voice_agent_sync_logs").insert(
                        {
                            "company_id": target_company_id,
                            "agent_id": camp.get("outbound_agent_id"),
                            "campaign_id": str(camp["id"]),
                            "cohort_id": cid,
                            "operation": "execute_outbound_campaign",
                            "provider": "sarvam",
                            "transport": "rest",
                            "status": "success" if chunk_rejected < len(chunk) else "failed",
                            "metadata": sanitize_provider_payload(
                                {
                                    "batch_id": batch_id,
                                    "source_type": source_type,
                                    "cohort_name": chunk_name,
                                    "recipient_count": len(chunk),
                                    "rejected_count": chunk_rejected,
                                }
                            ),
                            "created_by": user_id,
                        }
                    ).execute()
                except Exception:
                    pass
            except SarvamAPIError as exc:
                failed_count += len(chunk)
                chunk_errors.append(str(exc))
                supabase_admin.table("voiceagent_call_executions").update(
                    {"completion_status": "failed", "failure_reason": str(exc)[:500]}
                ).in_("id", chunk_exec_ids).execute()

        final_batch_status = (
            "submitted"
            if failed_count == 0
            else ("failed" if accepted_count == 0 else "partially_failed")
        )
        supabase_admin.table("voiceagent_survey_batches").update(
            {"status": final_batch_status}
        ).eq("id", batch_id).execute()

        if accepted_count == 0:
            raise HTTPException(
                status_code=502,
                detail=f"Sarvam rejected cohort submission: {'; '.join(chunk_errors) or 'All recipients rejected by provider'}",
            )

        return {
            "batch_id": batch_id,
            "batch_name": batch_name,
            "campaign_id": str(camp["id"]),
            "sarvam_campaign_id": sarvam_campaign_id,
            "campaign_name": camp.get("campaign_name"),
            "total_recipients": total_rows,
            "accepted_recipients": accepted_count,
            "rejected_recipients": len(invalid_rows) + failed_count,
            "invalid_rows": invalid_rows,
            "cohort_ids": cohort_ids,
            "status": final_batch_status,
            "call_execution_status": "queued",
        }

    # ------------------------------------------------------------------
    # 3b. Campaign-Specific Excel Template & Upload Execution
    # ------------------------------------------------------------------
    def generate_campaign_template(
        self,
        *,
        company_id: str,
        user_id: str,
        campaign_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        is_developer: bool = False,
    ) -> Tuple[bytes, str]:
        """Generate a campaign-specific .xlsx template pre-populated with authorized employees."""
        self._assert_can_initiate_calls(is_super_admin=is_super_admin, is_developer=is_developer)
        camp, _agent_row, var_defs = self._verify_campaign_for_company(
            company_id=company_id,
            campaign_id=campaign_id,
            user_id=user_id,
            is_developer=is_developer,
            is_company_admin=is_company_admin,
        )
        excel_vars = [v for v in var_defs if v["source"] == "excel"]
        if not excel_vars:
            raise HTTPException(
                status_code=400,
                detail="This campaign does not require supplementary Excel inputs.",
            )

        emp_data = self.list_company_employees(
            company_id=company_id,
            user_id=user_id,
            is_super_admin=is_developer,
            is_company_admin=is_company_admin,
        )
        employees = [e for e in (emp_data.get("items") or []) if e.get("contactable")]

        wb = Workbook()
        ws = wb.active
        ws.title = "Recipients"

        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        ref_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=10)
        ref_font = Font(color="475569", size=10)

        ref_headers = ["Employee ID", "Employee Name", "Department"]
        var_headers = [f"{v['label']} *" if v.get("required") else v["label"] for v in excel_vars]
        all_headers = ref_headers + var_headers

        ws.append(all_headers)
        for col_idx in range(1, len(all_headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")
            cell.protection = Protection(locked=True)

        max_row = max(len(employees) + 1, 2)
        for row_offset, emp in enumerate(employees, start=2):
            ws.cell(row=row_offset, column=1, value=emp["user_id"])
            ws.cell(row=row_offset, column=2, value=emp["name"])
            ws.cell(row=row_offset, column=3, value=emp.get("department_name") or "")
            for c_idx in range(1, 4):
                c = ws.cell(row=row_offset, column=c_idx)
                c.fill = ref_fill
                c.font = ref_font
                c.protection = Protection(locked=True)
            for v_offset in range(len(excel_vars)):
                c = ws.cell(row=row_offset, column=4 + v_offset, value="")
                c.protection = Protection(locked=False)

        # Add dropdown data validations for select & boolean columns
        for v_offset, vd in enumerate(excel_vars):
            col_letter = get_column_letter(4 + v_offset)
            if vd["type"] == "select" and vd.get("options"):
                opts = ",".join(str(o).replace('"', "") for o in vd["options"])
                dv = DataValidation(type="list", formula1=f'"{opts}"', allow_blank=not vd.get("required"))
                dv.error = f"Please select a valid option for {vd['label']}."
                dv.errorTitle = "Invalid Selection"
                ws.add_data_validation(dv)
                dv.add(f"{col_letter}2:{col_letter}{max_row}")
            elif vd["type"] == "boolean":
                dv = DataValidation(type="list", formula1='"true,false"', allow_blank=not vd.get("required"))
                ws.add_data_validation(dv)
                dv.add(f"{col_letter}2:{col_letter}{max_row}")

        # Column widths & sheet protection
        for col_idx, header_text in enumerate(all_headers, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = max(len(header_text) + 6, 22)
        ws.freeze_panes = "A2"
        ws.protection.sheet = True

        # Instructions Sheet
        ws_inst = wb.create_sheet(title="Instructions")
        ws_inst.append(["Campaign", str(camp.get("campaign_name") or "Outbound Campaign")])
        ws_inst.append(["Instructions", "1. Do NOT modify Employee ID, Employee Name, or Department columns."])
        ws_inst.append(["", "2. Fill only the supplementary columns in the 'Recipients' sheet."])
        ws_inst.append(["", "3. Columns marked with * are required."])
        ws_inst.append(["", "4. Invalid rows are rejected individually; valid rows proceed after confirmation."])
        ws_inst.append([])
        ws_inst.append(["Column Header", "Variable Key", "Type", "Required", "Allowed Options"])
        for vd in excel_vars:
            ws_inst.append(
                [
                    f"{vd['label']} *" if vd.get("required") else vd["label"],
                    vd["key"],
                    vd["type"],
                    "Yes" if vd.get("required") else "No",
                    ", ".join(vd.get("options") or []) if vd.get("options") else "—",
                ]
            )
        for col_idx in range(1, 6):
            ws_inst.column_dimensions[get_column_letter(col_idx)].width = 28

        buf = io.BytesIO()
        wb.save(buf)
        safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", str(camp.get("campaign_name") or "campaign")).strip("_") or "campaign"
        return buf.getvalue(), f"{safe_name}_template.xlsx"

    async def execute_excel(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        is_developer: bool = False,
        campaign_id: str,
        file_bytes: bytes,
        filename: str,
        content_type: Optional[str] = None,
        batch_name: Optional[str] = None,
        confirm: bool = False,
        client_request_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Validate uploaded .xlsx against Lucid employees/scope and optionally submit valid rows to Sarvam."""
        self._assert_can_initiate_calls(is_super_admin=is_super_admin, is_developer=is_developer)

        clean_filename = (filename or "").strip()
        if not clean_filename.lower().endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="Only .xlsx workbooks are supported.")
        norm_ct = (content_type or "").split(";", 1)[0].strip().lower()
        if norm_ct and norm_ct not in _ALLOWED_XLSX_MIME_TYPES:
            raise HTTPException(status_code=400, detail=f"Unsupported file MIME type: {norm_ct}")
        if not file_bytes or len(file_bytes) > _MAX_EXCEL_FILE_BYTES:
            raise HTTPException(status_code=400, detail="Excel file is empty or exceeds the 10 MB limit.")
        if not file_bytes.startswith(b"PK"):
            raise HTTPException(status_code=400, detail="Invalid or corrupted .xlsx file.")

        if confirm:
            dedupe_key = client_request_id or f"excel:{company_id}:{user_id}:{campaign_id}"
            import time
            now_m = time.monotonic()
            if dedupe_key in _recent_survey_requests and (now_m - _recent_survey_requests[dedupe_key]) < _EXECUTE_COOLDOWN_SECONDS:
                raise HTTPException(
                    status_code=429,
                    detail="Duplicate or rapid submission detected. Please wait before re-submitting.",
                )
            _recent_survey_requests[dedupe_key] = now_m

        camp, _agent_row, var_defs = self._verify_campaign_for_company(
            company_id=company_id,
            campaign_id=campaign_id,
            user_id=user_id,
            is_developer=is_developer,
            is_company_admin=is_company_admin,
        )
        camp_status = str(camp.get("campaign_status") or "unknown").lower()
        sarvam_campaign_id = str(camp.get("sarvam_campaign_id") or "").strip()
        if not sarvam_campaign_id or camp_status in _INELIGIBLE_COHORT_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Campaign '{camp.get('campaign_name')}' (status={camp_status}) is not eligible for cohort streaming.",
            )

        excel_vars = [v for v in var_defs if v["source"] == "excel"]
        if not excel_vars:
            raise HTTPException(
                status_code=400,
                detail="This campaign does not accept supplementary Excel inputs.",
            )

        try:
            wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Unable to parse .xlsx workbook.") from exc

        ws = wb["Recipients"] if "Recipients" in wb.sheetnames else wb.active
        rows_iter = ws.iter_rows(values_only=True)
        try:
            raw_headers = next(rows_iter)
        except StopIteration:
            raise HTTPException(status_code=400, detail="Uploaded workbook is empty.")

        def _norm_header(h: Any) -> str:
            return re.sub(r"\s+", " ", str(h or "").replace("*", "").strip()).lower()

        header_idx_by_norm: Dict[str, int] = {}
        for idx, h in enumerate(raw_headers):
            nh = _norm_header(h)
            if nh and nh not in header_idx_by_norm:
                header_idx_by_norm[nh] = idx

        emp_id_col = header_idx_by_norm.get("employee id")
        if emp_id_col is None:
            emp_id_col = header_idx_by_norm.get("employee_id")
        if emp_id_col is None:
            emp_id_col = header_idx_by_norm.get("user_id")
        if emp_id_col is None:
            raise HTTPException(status_code=400, detail="Missing required 'Employee ID' column in workbook.")

        var_col_map: Dict[str, int] = {}
        missing_required_cols: List[str] = []
        for vd in excel_vars:
            col_i = header_idx_by_norm.get(_norm_header(vd["label"]))
            if col_i is None:
                col_i = header_idx_by_norm.get(_norm_header(vd["key"]))
            if col_i is not None:
                var_col_map[vd["key"]] = col_i
            elif vd.get("required"):
                missing_required_cols.append(vd["label"])

        if missing_required_cols:
            raise HTTPException(
                status_code=400,
                detail=f"Missing required column(s) in workbook: {', '.join(missing_required_cols)}",
            )

        parsed_rows: List[Tuple[int, Tuple[Any, ...]]] = []
        for row_num, row_vals in enumerate(rows_iter, start=2):
            if not row_vals or all(v is None or (isinstance(v, str) and not v.strip()) for v in row_vals):
                continue
            parsed_rows.append((row_num, row_vals))
            if len(parsed_rows) > _MAX_EXCEL_ROWS:
                raise HTTPException(
                    status_code=400,
                    detail=f"Workbook exceeds maximum allowed {_MAX_EXCEL_ROWS} rows.",
                )

        if not parsed_rows:
            raise HTTPException(status_code=400, detail="Workbook contains no data rows.")

        # Preload candidate employees from public.users
        candidate_ids = list(
            {
                str(r[emp_id_col]).strip()
                for _, r in parsed_rows
                if emp_id_col < len(r) and r[emp_id_col] is not None and str(r[emp_id_col]).strip()
            }
        )
        users_by_id: Dict[str, Dict[str, Any]] = {}
        if candidate_ids:
            u_resp = (
                supabase_admin.table("users")
                .select(
                    "user_id, name, email, phone, company_id, function_id, sub_function_id, manager_id, is_active, "
                    "function:function(function_name), sub_function:sub_function(sub_function_name)"
                )
                .in_("user_id", candidate_ids)
                .execute()
            )
            users_by_id = {str(u["user_id"]): u for u in (u_resp.data or [])}

        company_wide, auth_dept_ids = self._get_manager_scope(
            company_id=company_id,
            user_id=user_id,
            is_super_admin=is_developer,
            is_company_admin=is_company_admin,
        )

        seen_emp_ids: Set[str] = set()
        valid_targets: List[Dict[str, Any]] = []
        valid_preview: List[Dict[str, Any]] = []
        invalid_rows: List[Dict[str, Any]] = []

        for row_num, row_vals in parsed_rows:
            raw_eid = row_vals[emp_id_col] if emp_id_col < len(row_vals) else None
            eid = str(raw_eid).strip() if raw_eid is not None else ""
            if not eid:
                invalid_rows.append(
                    {"row_number": row_num, "employee_id": None, "reason": "Missing employee_id", "stage": "identity"}
                )
                continue

            if eid in seen_emp_ids:
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid,
                        "reason": "Duplicate employee_id in upload",
                        "stage": "duplicate",
                    }
                )
                continue
            seen_emp_ids.add(eid)

            u = users_by_id.get(eid)
            if not u or str(u.get("company_id") or "") != company_id:
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid,
                        "reason": "Employee not found in company",
                        "stage": "identity",
                    }
                )
                continue

            if u.get("is_active") is False:
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid,
                        "reason": "Employee is inactive",
                        "stage": "identity",
                    }
                )
                continue

            if not self._is_employee_in_scope(
                u, user_id=user_id, company_wide=company_wide, auth_dept_ids=auth_dept_ids
            ):
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid,
                        "reason": "Employee outside manager scope",
                        "stage": "authorization",
                    }
                )
                continue

            norm_phone, phone_err = normalize_phone_e164(u.get("phone"))
            if not norm_phone:
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid,
                        "reason": phone_err or "Invalid phone number",
                        "stage": "phone",
                    }
                )
                continue

            excel_vals: Dict[str, str] = {}
            var_err: Optional[str] = None
            for vd in excel_vars:
                c_idx = var_col_map.get(vd["key"])
                raw_cell = row_vals[c_idx] if (c_idx is not None and c_idx < len(row_vals)) else None
                parsed_val, err = _validate_excel_cell_value(vd, raw_cell)
                if err:
                    var_err = err
                    break
                if parsed_val is not None:
                    excel_vals[vd["key"]] = parsed_val

            if var_err:
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid,
                        "reason": var_err,
                        "stage": "variable_validation",
                    }
                )
                continue

            fn_obj = u.get("function") if isinstance(u.get("function"), dict) else {}
            sub_obj = u.get("sub_function") if isinstance(u.get("sub_function"), dict) else {}
            target_info = {
                "user_id": eid,
                "name": str(u.get("name") or "Employee"),
                "email": u.get("email"),
                "phone": norm_phone,
                "department_id": str(u["function_id"]) if u.get("function_id") else None,
                "department_name": str(fn_obj.get("function_name") or "") or None,
                "sub_department_name": str(sub_obj.get("sub_function_name") or "") or None,
                "manager_id": str(u["manager_id"]) if u.get("manager_id") else None,
            }
            target_info["app_variables"] = self._build_app_variables(
                var_defs, target_info, company_id, excel_vars=excel_vals
            )
            valid_targets.append(target_info)
            valid_preview.append(
                {
                    "row_number": row_num,
                    "employee_id": eid,
                    "name": target_info["name"],
                    "masked_phone": mask_phone_number(norm_phone),
                    "department_name": target_info["department_name"],
                    "excel_variables": excel_vals,
                }
            )

        if not confirm:
            return {
                "preview": True,
                "campaign_id": str(camp["id"]),
                "campaign_name": camp.get("campaign_name"),
                "original_filename": clean_filename,
                "total_rows": len(parsed_rows),
                "valid_rows": len(valid_targets),
                "invalid_rows_count": len(invalid_rows),
                "valid_records": valid_preview,
                "invalid_rows": invalid_rows,
                "can_submit": len(valid_targets) > 0,
            }

        if not valid_targets:
            raise HTTPException(
                status_code=400,
                detail="No valid employees found in workbook. Nothing was submitted to Sarvam.",
            )

        resolved_batch_name = (batch_name or "").strip() or (
            f"{camp.get('campaign_name') or 'Voice Survey'} Excel {datetime.now(timezone.utc).strftime('%Y-%m-%d %H%M')}"
        )
        return await self._persist_and_submit_batch(
            target_company_id=company_id,
            user_id=user_id,
            camp=camp,
            sarvam_campaign_id=sarvam_campaign_id,
            source_type="excel_upload",
            department_id=None,
            batch_name=resolved_batch_name,
            original_filename=clean_filename,
            total_rows=len(parsed_rows),
            valid_targets=valid_targets,
            invalid_rows=invalid_rows,
        )

    # ------------------------------------------------------------------
    # 4. Batch & Execution Queries + Signed Recording URL
    # ------------------------------------------------------------------
    def get_batch_detail(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        batch_id: str,
    ) -> Dict[str, Any]:
        b_resp = (
            supabase_admin.table("voiceagent_survey_batches")
            .select("*")
            .eq("id", batch_id)
            .maybe_single()
            .execute()
        )
        batch = b_resp.data if b_resp else None
        if not batch:
            raise HTTPException(status_code=404, detail="Batch not found.")
        if not is_super_admin:
            if str(batch["company_id"]) != company_id:
                raise HTTPException(status_code=403, detail="Forbidden.")
            if not is_company_admin and str(batch.get("created_by_user_id") or "") != user_id:
                raise HTTPException(status_code=403, detail="Forbidden.")

        ex_rows = (
            supabase_admin.table("voiceagent_call_executions")
            .select("id, cohort_id, completion_status, connectivity_status")
            .eq("batch_id", batch_id)
            .eq("is_latest_attempt", True)
            .execute()
            .data
            or []
        )
        return {
            **batch,
            "cohort_ids": sorted({str(e["cohort_id"]) for e in ex_rows if e.get("cohort_id")}),
            "execution_summary": {
                "total": len(ex_rows),
                "queued": sum(1 for e in ex_rows if e.get("completion_status") == "queued"),
                "completed": sum(1 for e in ex_rows if e.get("completion_status") == "completed"),
                "partial": sum(1 for e in ex_rows if e.get("completion_status") == "partial"),
                "failed": sum(1 for e in ex_rows if e.get("completion_status") == "failed"),
            },
        }

    def list_executions(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        filter_company_id: Optional[str] = None,
        department_id: Optional[str] = None,
        campaign_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        status: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        limit: int = 100,
    ) -> Dict[str, Any]:
        target_company = filter_company_id if (is_super_admin and filter_company_id and filter_company_id != "all") else (None if is_super_admin and filter_company_id == "all" else company_id)

        q = (
            supabase_admin.table("voiceagent_call_executions")
            .select(
                "id, company_id, outbound_campaign_id, sarvam_campaign_id, batch_id, employee_user_id, "
                "department_id, department_name_snapshot, initiated_by_user_id, recipient_name, recipient_phone, "
                "user_identifier, cohort_id, attempt_id, interaction_id, retry_attempt, is_latest_attempt, "
                "connectivity_status, completion_status, failure_reason, duration_seconds, executed_at, "
                "start_datetime, end_datetime, output_agent_variables, recording_storage_path, created_at"
            )
            .eq("is_latest_attempt", True)
            .order("created_at", desc=True)
            .limit(min(max(limit, 1), 500))
        )
        if target_company:
            q = q.eq("company_id", target_company)
        if department_id:
            q = q.eq("department_id", department_id)
        if campaign_id:
            q = q.eq("outbound_campaign_id", campaign_id)
        if batch_id:
            q = q.eq("batch_id", batch_id)
        if employee_id:
            q = q.eq("employee_user_id", employee_id)
        if status and status != "all":
            q = q.eq("completion_status", status)
        if start_date:
            q = q.gte("created_at", start_date)
        if end_date:
            q = q.lte("created_at", end_date)

        rows = q.execute().data or []

        if not is_super_admin and not is_company_admin:
            _, auth_dept_ids = self._get_manager_scope(
                company_id=company_id, user_id=user_id, is_super_admin=False, is_company_admin=False
            )
            # Direct reports
            dr_rows = (
                supabase_admin.table("users")
                .select("user_id")
                .eq("company_id", company_id)
                .eq("manager_id", user_id)
                .execute()
                .data
                or []
            )
            direct_ids = {str(d["user_id"]) for d in dr_rows}
            rows = [
                r
                for r in rows
                if str(r.get("employee_user_id") or "") == user_id
                or str(r.get("initiated_by_user_id") or "") == user_id
                or str(r.get("employee_user_id") or "") in direct_ids
                or (r.get("department_id") and str(r["department_id"]) in auth_dept_ids)
            ]

        # Enrich campaign & batch names
        camp_names: Dict[str, str] = {}
        try:
            c_rows = supabase_admin.table("outbound_campaigns").select("id, campaign_name").execute().data or []
            camp_names = {str(c["id"]): str(c.get("campaign_name") or "") for c in c_rows}
        except Exception:
            pass

        items: List[Dict[str, Any]] = []
        for r in rows:
            items.append(
                {
                    **r,
                    "recipient_phone": (
                        r.get("recipient_phone")
                        if (is_super_admin or is_company_admin)
                        else mask_phone_number(str(r.get("recipient_phone") or ""))
                    ),
                    "campaign_name": camp_names.get(str(r.get("outbound_campaign_id") or "")) or r.get("sarvam_campaign_id"),
                    "has_recording": bool(r.get("recording_storage_path")),
                }
            )
        return {"items": items, "total": len(items)}

    def get_execution_detail(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        execution_id: str,
    ) -> Dict[str, Any]:
        resp = (
            supabase_admin.table("voiceagent_call_executions")
            .select("*")
            .eq("id", execution_id)
            .maybe_single()
            .execute()
        )
        ex = resp.data if resp else None
        if not ex:
            raise HTTPException(status_code=404, detail="Execution record not found.")

        if not is_super_admin:
            if str(ex["company_id"]) != company_id:
                raise HTTPException(status_code=403, detail="Forbidden.")
            if not is_company_admin and str(ex.get("employee_user_id") or "") != user_id and str(ex.get("initiated_by_user_id") or "") != user_id:
                _, auth_dept_ids = self._get_manager_scope(
                    company_id=company_id, user_id=user_id, is_super_admin=False, is_company_admin=False
                )
                in_dept = bool(ex.get("department_id") and str(ex["department_id"]) in auth_dept_ids)
                is_mgr = False
                if ex.get("employee_user_id"):
                    u_r = (
                        supabase_admin.table("users")
                        .select("manager_id")
                        .eq("user_id", str(ex["employee_user_id"]))
                        .maybe_single()
                        .execute()
                    )
                    is_mgr = bool(u_r and u_r.data and str(u_r.data.get("manager_id") or "") == user_id)
                if not in_dept and not is_mgr:
                    raise HTTPException(status_code=403, detail="Forbidden.")

        # Fetch all retry attempts for this logical call
        attempts = (
            supabase_admin.table("voiceagent_call_executions")
            .select("id, retry_attempt, attempt_id, interaction_id, connectivity_status, completion_status, duration_seconds, executed_at, failure_reason")
            .eq("user_identifier", ex["user_identifier"])
            .order("retry_attempt")
            .execute()
            .data
            or []
        )

        signed_recording_url: Optional[str] = None
        if ex.get("recording_storage_path"):
            try:
                signed = supabase_admin.storage.from_("voice-recordings").create_signed_url(
                    str(ex["recording_storage_path"]), 300
                )
                signed_recording_url = (signed or {}).get("signedURL") or (signed or {}).get("signedUrl")
            except Exception as exc:
                logger.warning("Failed to sign recording URL for execution_id=%s: %s", execution_id, exc)

        return {
            **ex,
            "recipient_phone": (
                ex.get("recipient_phone")
                if (is_super_admin or is_company_admin)
                else mask_phone_number(str(ex.get("recipient_phone") or ""))
            ),
            "attempts": attempts,
            "signed_recording_url": signed_recording_url,
        }
