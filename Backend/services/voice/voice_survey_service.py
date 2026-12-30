from __future__ import annotations

from datetime import date, datetime, timezone
import io
import logging
import math
import re
import regex as regex_lib
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import uuid4
from zoneinfo import ZoneInfo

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


def parse_campaign_input_variables(
    campaign_row: Optional[Dict[str, Any]],
    *,
    active_only: bool = True,
) -> List[Dict[str, Any]]:
    """Read campaign-specific input_variables from outbound_campaigns.input_variables."""
    if not campaign_row:
        return []
    raw_vars = campaign_row.get("input_variables")
    if not isinstance(raw_vars, list):
        return []

    definitions: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()
    for item in raw_vars:
        if not isinstance(item, dict):
            continue
        is_active = bool(item.get("active", True))
        if active_only and not is_active:
            continue
        clean_key = str(item.get("key") or "").strip()
        if not clean_key or clean_key.lower() in seen_keys:
            continue
        seen_keys.add(clean_key.lower())
        norm_type = str(item.get("type") or "text").strip().lower()
        if norm_type not in _ALLOWED_VARIABLE_TYPES:
            norm_type = "text"
        clean_options = (
            [str(o).strip() for o in (item.get("options") or []) if str(o).strip()]
            if norm_type == "select"
            else None
        )
        entry: Dict[str, Any] = {
            "key": clean_key,
            "label": str(item.get("label") or clean_key.replace("_", " ").title()).strip(),
            "type": norm_type,
            "required": bool(item.get("required", True)),
            "description": str(item.get("description") or "").strip() or None,
            "active": is_active,
        }
        if clean_options:
            entry["options"] = clean_options
        if "validation" in item and item.get("validation") is not None:
            entry["validation"] = item.get("validation")
        definitions.append(entry)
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


_ALLOWED_RUNTIME_VALIDATION_KEYS: Dict[str, Set[str]] = {
    "text": {"min_length", "max_length", "pattern"},
    "number": {"min", "max", "integer_only"},
    "date": {"format", "min_date", "max_date"},
    "select": set(),
    "boolean": set(),
}
_MAX_TEXT_INPUT_LEN = 5000
_MAX_REGEX_PATTERN_LEN = 256
_DEFAULT_APP_TIMEZONE = ZoneInfo("Asia/Kolkata")
_REDOS_NESTED_QUANTIFIER_RE = re.compile(r"\((?:[^()\\]|\\.)*[+*](?:[^()\\]|\\.)*\)[+*{]")


def _resolve_date_bound(bound_val: Any, tz_name: Optional[str] = None) -> Tuple[Optional[date], Optional[str]]:
    if bound_val is None or (isinstance(bound_val, str) and not bound_val.strip()):
        return None, None
    s = str(bound_val).strip()
    if s.lower() == "today":
        try:
            tz = ZoneInfo(tz_name) if tz_name else _DEFAULT_APP_TIMEZONE
        except Exception:
            tz = _DEFAULT_APP_TIMEZONE
        return datetime.now(tz).date(), None
    try:
        return datetime.strptime(s, "%Y-%m-%d").date(), None
    except ValueError:
        return None, f"Invalid date boundary '{s}' in validation configuration."


def _validate_single_variable(
    var_def: Dict[str, Any],
    raw_val: Any,
) -> Tuple[Any, Optional[str]]:
    """Validate and normalize a single campaign input variable against its DB-driven rules."""
    key_label = var_def.get("label") or var_def["key"]
    var_type = str(var_def.get("type") or "text").strip().lower()
    if var_type not in _ALLOWED_VARIABLE_TYPES:
        return None, f"Unsupported variable type '{var_type}' for {key_label}."

    required = bool(var_def.get("required"))
    rules = var_def.get("validation")
    if rules is not None:
        if not isinstance(rules, dict):
            return None, f"Malformed validation configuration for {key_label}."
        allowed_rule_keys = _ALLOWED_RUNTIME_VALIDATION_KEYS.get(var_type, set())
        unsupported = set(rules.keys()) - allowed_rule_keys
        if unsupported:
            return None, f"Unsupported validation rule(s) for {key_label}: {', '.join(sorted(unsupported))}."
    else:
        rules = {}

    if raw_val is None or (isinstance(raw_val, str) and not raw_val.strip()):
        if required:
            return None, f"{key_label} is required."
        return None, None

    if var_type == "text":
        text = str(raw_val).strip()
        if len(text) > _MAX_TEXT_INPUT_LEN:
            return None, f"{key_label} exceeds maximum allowed length of {_MAX_TEXT_INPUT_LEN} characters."
        min_len = rules.get("min_length")
        max_len = rules.get("max_length")
        pattern = rules.get("pattern")
        if min_len is not None:
            if isinstance(min_len, bool) or not isinstance(min_len, int) or min_len < 0:
                return None, f"Invalid min_length configuration for {key_label}."
            if len(text) < min_len:
                return None, f"{key_label} must be at least {min_len} character(s)."
        if max_len is not None:
            if isinstance(max_len, bool) or not isinstance(max_len, int) or max_len < 1:
                return None, f"Invalid max_length configuration for {key_label}."
            if len(text) > max_len:
                return None, f"{key_label} must be at most {max_len} character(s)."
        if min_len is not None and max_len is not None and min_len > max_len:
            return None, f"Invalid length range configuration for {key_label}."
        if pattern is not None and str(pattern).strip():
            pat_str = str(pattern)
            if len(pat_str) > _MAX_REGEX_PATTERN_LEN:
                return None, f"Regex pattern for {key_label} exceeds maximum allowed length."
            if _REDOS_NESTED_QUANTIFIER_RE.search(pat_str):
                return None, f"Unsafe regex pattern configured for {key_label}."
            try:
                compiled = regex_lib.compile(pat_str)
                matched = compiled.search(text, timeout=0.05)
            except TimeoutError:
                return None, f"Regex validation timed out for {key_label}."
            except (regex_lib.error, re.error):
                return None, f"Invalid regex pattern configured for {key_label}."
            if not matched:
                return None, f"{key_label} does not match the required format."
        return text, None

    if var_type == "number":
        if isinstance(raw_val, bool):
            return None, f"{key_label} must be a valid number."
        try:
            num = float(raw_val) if not isinstance(raw_val, (int, float)) else raw_val
        except (TypeError, ValueError):
            return None, f"{key_label} must be a valid number."
        if not math.isfinite(num):
            return None, f"{key_label} must be a finite number."

        int_only = rules.get("integer_only")
        if int_only is not None and not isinstance(int_only, bool):
            return None, f"Invalid integer_only configuration for {key_label}."
        if int_only:
            if isinstance(num, float) and not num.is_integer():
                return None, f"{key_label} must be a whole number."
            num = int(num)
        elif isinstance(num, float) and num.is_integer():
            num = int(num)

        min_v = rules.get("min")
        max_v = rules.get("max")
        if min_v is not None and (isinstance(min_v, bool) or not isinstance(min_v, (int, float)) or not math.isfinite(min_v)):
            return None, f"Invalid min configuration for {key_label}."
        if max_v is not None and (isinstance(max_v, bool) or not isinstance(max_v, (int, float)) or not math.isfinite(max_v)):
            return None, f"Invalid max configuration for {key_label}."
        if min_v is not None and max_v is not None and min_v > max_v:
            return None, f"Invalid numeric range configuration for {key_label}."
        if min_v is not None and max_v is not None and (num < min_v or num > max_v):
            return None, f"Value must be between {min_v} and {max_v}."
        if min_v is not None and num < min_v:
            return None, f"{key_label} must be at least {min_v}."
        if max_v is not None and num > max_v:
            return None, f"{key_label} must be at most {max_v}."
        return num, None

    if var_type == "date":
        fmt = rules.get("format") or "YYYY-MM-DD"
        if fmt != "YYYY-MM-DD":
            return None, f"Unsupported date format '{fmt}' configured for {key_label}."
        if isinstance(raw_val, datetime):
            parsed_dt = raw_val.date()
        elif isinstance(raw_val, date):
            parsed_dt = raw_val
        else:
            s = str(raw_val).strip()
            try:
                parsed_dt = datetime.strptime(s, "%Y-%m-%d").date()
            except ValueError:
                return None, f"{key_label} must be a valid date in YYYY-MM-DD format."

        min_dt, min_err = _resolve_date_bound(rules.get("min_date"))
        if min_err:
            return None, min_err
        max_dt, max_err = _resolve_date_bound(rules.get("max_date"))
        if max_err:
            return None, max_err
        if min_dt is not None and max_dt is not None and min_dt > max_dt:
            return None, f"Invalid date range configuration for {key_label}."
        if min_dt is not None and parsed_dt < min_dt:
            return None, f"{key_label} must be on or after {min_dt.isoformat()}."
        if max_dt is not None and parsed_dt > max_dt:
            return None, f"{key_label} must be on or before {max_dt.isoformat()}."
        return parsed_dt.isoformat(), None

    if var_type == "boolean":
        if isinstance(raw_val, bool):
            return raw_val, None
        if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
            if raw_val == 1:
                return True, None
            if raw_val == 0:
                return False, None
            return None, f"{key_label} must be true/false or yes/no."
        s = str(raw_val).strip().lower()
        if s in ("true", "yes", "1"):
            return True, None
        if s in ("false", "no", "0"):
            return False, None
        return None, f"{key_label} must be true/false or yes/no."

    if var_type == "select":
        s = str(raw_val).strip()
        options = var_def.get("options") or []
        if not isinstance(options, list) or not options:
            return None, f"No allowed options configured for {key_label}."
        by_lower = {str(o).strip().lower(): str(o).strip() for o in options if str(o).strip()}
        if s.lower() not in by_lower:
            return None, f"Invalid option '{s}' for {key_label}. Allowed: {', '.join(by_lower.values())}."
        return by_lower[s.lower()], None

    return str(raw_val).strip(), None


def validate_campaign_input_variables(
    input_variables: List[Dict[str, Any]],
    row_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Generic DB-driven validator for campaign input_variables against a single row's data."""
    active_vars: List[Dict[str, Any]] = []
    seen_keys: Set[str] = set()
    for item in input_variables or []:
        if not isinstance(item, dict):
            continue
        if not bool(item.get("active", True)):
            continue
        k = str(item.get("key") or "").strip()
        if not k or k in seen_keys:
            continue
        seen_keys.add(k)
        active_vars.append(item)

    validated_data: Dict[str, Any] = {}
    errors: List[Dict[str, str]] = []

    if not isinstance(row_data, dict):
        return {
            "is_valid": False,
            "validated_data": {},
            "errors": [{"field": "_row", "message": "Row data must be an object."}],
        }

    # Reject unknown / unconfigured keys present in row_data
    for raw_key, raw_val in row_data.items():
        clean_rk = str(raw_key).strip()
        if clean_rk not in seen_keys and raw_val is not None and str(raw_val).strip() != "":
            errors.append(
                {
                    "field": clean_rk,
                    "message": f"Unknown or unconfigured variable: '{clean_rk}'.",
                }
            )

    for vd in active_vars:
        key = str(vd["key"]).strip()
        parsed_val, err = _validate_single_variable(vd, row_data.get(key))
        if err:
            errors.append({"field": key, "message": err})
        elif parsed_val is not None:
            validated_data[key] = parsed_val

    return {
        "is_valid": len(errors) == 0,
        "validated_data": validated_data,
        "errors": errors,
    }


def _coerce_phone_str(raw: Any) -> str:
    """Convert raw Excel cell value (including int/float) into a trimmed string."""
    if raw is None:
        return ""
    if isinstance(raw, bool):
        return ""
    if isinstance(raw, float):
        if raw.is_integer():
            return str(int(raw))
        return str(raw).strip()
    if isinstance(raw, int):
        return str(raw)
    return str(raw).strip()


def validate_bulk_phone_10_digit(raw: Any) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Validate a 10-digit phone number for bulk Excel upload.

    Returns (e164_phone, display_10_digit, error_reason).
    """
    raw_str = _coerce_phone_str(raw)
    if not raw_str:
        return None, None, "Missing phone_number"
    cleaned = re.sub(r"[\s\-()]+", "", raw_str)
    if not re.fullmatch(r"\d{10}", cleaned):
        return None, None, "Invalid phone_number (must be a 10-digit phone number)"
    return f"+91{cleaned}", cleaned, None


def normalize_phone_e164(raw: Optional[str]) -> Tuple[Optional[str], Optional[str]]:
    """Normalize 10-digit Indian or E.164 phone numbers; return (normalized, error_reason)."""
    raw_str = _coerce_phone_str(raw)
    if not raw_str:
        return None, "Missing phone number"
    cleaned = re.sub(r"[\s\-()]+", "", raw_str)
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


class ExcelRowPayload(BaseModel):
    row_number: int = Field(..., ge=1)
    employee_id: Optional[str] = None
    user_name: Optional[str] = None
    phone_number: Optional[str] = None
    excel_variables: Dict[str, Any] = Field(default_factory=dict)


class ExcelRevalidateRequest(BaseModel):
    company_id: Optional[str] = None
    campaign_id: str = Field(..., min_length=1)
    batch_id: Optional[str] = None
    row_number: int = Field(..., ge=1)
    employee_id: Optional[str] = None
    user_name: Optional[str] = None
    phone_number: Optional[str] = None
    excel_variables: Dict[str, Any] = Field(default_factory=dict)
    existing_valid_employee_ids: List[str] = Field(default_factory=list)
    existing_valid_phones: List[str] = Field(default_factory=list)


class ExcelSubmitRequest(BaseModel):
    company_id: Optional[str] = None
    campaign_id: str = Field(..., min_length=1)
    batch_id: Optional[str] = None
    original_filename: Optional[str] = Field(default="upload.xlsx", max_length=255)
    batch_name: Optional[str] = Field(default=None, max_length=200)
    client_request_id: Optional[str] = Field(default=None, max_length=128)
    rows: List[ExcelRowPayload] = Field(default_factory=list, max_length=10000)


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
        """Extract declared input/app variable names from outbound_agents.agent_config if present."""
        if not agent_row or not isinstance(agent_row.get("agent_config"), dict):
            return None
        cfg = agent_row["agent_config"]
        for field in ("app_variables", "input_variables", "variables"):
            raw = cfg.get(field)
            if isinstance(raw, dict):
                return {str(k).strip() for k in raw.keys() if str(k).strip()}
            if isinstance(raw, list):
                names: Set[str] = set()
                for item in raw:
                    if isinstance(item, str) and item.strip():
                        names.add(item.strip())
                    elif isinstance(item, dict):
                        n = str(item.get("name") or item.get("key") or "").strip()
                        if n:
                            names.add(n)
                return names
        return None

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

        var_defs = parse_campaign_input_variables(camp, active_only=True)
        return camp, agent_row, var_defs

    @classmethod
    def _build_app_variables(
        cls,
        var_defs: List[Dict[str, Any]],
        target: Dict[str, Any],
        company_id: str,
        excel_vars: Optional[Dict[str, Any]] = None,
        agent_row: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Construct Sarvam app_variables from configured campaign/agent variables only."""
        app_vars: Dict[str, Any] = {}
        excel_map = excel_vars or {}
        var_keys = {vd["key"] for vd in var_defs}
        agent_allowed = cls._extract_agent_input_variable_names(agent_row)

        if target.get("name") and (
            "name" in var_keys or (agent_allowed is not None and "name" in agent_allowed)
        ):
            app_vars["name"] = target["name"]
        if target.get("department_name") and (
            "department" in var_keys or (agent_allowed is not None and "department" in agent_allowed)
        ):
            app_vars["department"] = target["department_name"]

        for vd in var_defs:
            key = vd["key"]
            if key in excel_map and excel_map[key] is not None:
                app_vars[key] = excel_map[key]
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
            var_defs = parse_campaign_input_variables(r, active_only=True)
            requires_excel = len(var_defs) > 0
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
                    "configured_input_variables": [v["key"] for v in var_defs],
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

        camp, agent_row, var_defs = self._verify_campaign_for_company(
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
            target_info["app_variables"] = self._build_app_variables(
                var_defs, target_info, target_company_id, agent_row=agent_row
            )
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
        # For cross-company Developers, created_by_user_id must be NULL if their home company != target_company_id
        # to satisfy trg_validate_voiceagent_survey_batch_integrity when running under service_role.
        resolved_creator_id: Optional[str] = user_id
        try:
            u_comp = (
                supabase_admin.table("users")
                .select("company_id")
                .eq("user_id", user_id)
                .maybe_single()
                .execute()
            )
            if u_comp and u_comp.data and str(u_comp.data.get("company_id") or "") != target_company_id:
                resolved_creator_id = None
        except Exception:
            pass

        batch_insert = (
            supabase_admin.table("voiceagent_survey_batches")
            .insert(
                {
                    "company_id": target_company_id,
                    "outbound_campaign_id": str(camp["id"]),
                    "created_by_user_id": resolved_creator_id,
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
                                    "failure_reason": str(ur.get("reason") or "Rejected during cohort submission")[:500],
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
                detail=f"Campaign cohort submission rejected: {'; '.join(chunk_errors) or 'All recipients were rejected'}",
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
        """Generate a campaign-specific bulk .xlsx template with user_name, phone_number, and any campaign variables."""
        self._assert_can_initiate_calls(is_super_admin=is_super_admin, is_developer=is_developer)
        camp, agent_row, var_defs = self._verify_campaign_for_company(
            company_id=company_id,
            campaign_id=campaign_id,
            user_id=user_id,
            is_developer=is_developer,
            is_company_admin=is_company_admin,
        )
        excel_vars = var_defs or []

        wb = Workbook()
        ws = wb.active
        ws.title = "Recipients"

        header_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
        header_font = Font(color="FFFFFF", bold=True, size=10)

        base_headers = ["user_name", "phone_number"]
        var_headers = [f"{v['label']} *" if v.get("required") else v["label"] for v in excel_vars]
        all_headers = base_headers + var_headers

        ws.append(all_headers)
        for col_idx in range(1, len(all_headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="left", vertical="center")

        # Format phone_number column as text so Excel preserves leading digits cleanly
        for r_idx in range(2, 1002):
            ws.cell(row=r_idx, column=2).number_format = "@"

        # Add dropdown data validations for select & boolean columns
        for v_offset, vd in enumerate(excel_vars):
            col_letter = get_column_letter(3 + v_offset)
            if vd["type"] == "select" and vd.get("options"):
                opts = ",".join(str(o).replace('"', "") for o in vd["options"])
                dv = DataValidation(type="list", formula1=f'"{opts}"', allow_blank=not vd.get("required"))
                dv.error = f"Please select a valid option for {vd['label']}."
                dv.errorTitle = "Invalid Selection"
                ws.add_data_validation(dv)
                dv.add(f"{col_letter}2:{col_letter}1001")
            elif vd["type"] == "boolean":
                dv = DataValidation(type="list", formula1='"true,false"', allow_blank=not vd.get("required"))
                ws.add_data_validation(dv)
                dv.add(f"{col_letter}2:{col_letter}1001")

        # Column widths & freeze header row
        for col_idx, header_text in enumerate(all_headers, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = max(len(header_text) + 6, 22)
        ws.freeze_panes = "A2"

        # Instructions Sheet
        ws_inst = wb.create_sheet(title="Instructions")
        ws_inst.append(["Campaign", str(camp.get("campaign_name") or "Outbound Campaign")])
        ws_inst.append(["Instructions", "1. Fill 'user_name' (required) and 'phone_number' (required, 10-digit mobile number, e.g. 9876543210)."])
        ws_inst.append(["", "2. Fill any additional campaign-specific columns in the 'Recipients' sheet."])
        ws_inst.append(["", "3. Columns marked with * are required."])
        ws_inst.append(["", "4. Invalid rows (such as non-10-digit phone numbers) will be flagged with validation errors after upload."])
        if excel_vars:
            ws_inst.append([])
            ws_inst.append(["Column Header", "Variable Key", "Type", "Required", "Allowed Options", "Description"])
            for vd in excel_vars:
                ws_inst.append(
                    [
                        f"{vd['label']} *" if vd.get("required") else vd["label"],
                        vd["key"],
                        vd["type"],
                        "Yes" if vd.get("required") else "No",
                        ", ".join(vd.get("options") or []) if vd.get("options") else "—",
                        vd.get("description") or "—",
                    ]
                )
        for col_idx in range(1, 7):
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

        camp, agent_row, var_defs = self._verify_campaign_for_company(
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

        excel_vars = var_defs or []

        try:
            wb = load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Unable to parse .xlsx workbook.") from exc

        try:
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
                if not nh:
                    continue
                if nh not in header_idx_by_norm:
                    header_idx_by_norm[nh] = idx

            emp_id_col = header_idx_by_norm.get("_lucid_employee_id")
            if emp_id_col is None:
                emp_id_col = header_idx_by_norm.get("employee id")
            if emp_id_col is None:
                emp_id_col = header_idx_by_norm.get("employee_id")
            if emp_id_col is None:
                emp_id_col = header_idx_by_norm.get("user_id")

            user_name_col = header_idx_by_norm.get("user_name")
            if user_name_col is None:
                user_name_col = header_idx_by_norm.get("user name")
            phone_number_col = header_idx_by_norm.get("phone_number")
            if phone_number_col is None:
                phone_number_col = header_idx_by_norm.get("phone number")

            is_bulk_contact_mode = emp_id_col is None
            if is_bulk_contact_mode:
                if user_name_col is None or phone_number_col is None:
                    raise HTTPException(
                        status_code=400,
                        detail="Missing required columns in workbook: 'user_name' and 'phone_number'.",
                    )
                reserved_cols = {user_name_col, phone_number_col}
            else:
                fixed_ref_norms = {"_lucid_employee_id", "employee id", "employee_id", "user_id", "employee name", "phone number"}
                reserved_cols = {
                    idx
                    for idx, h in enumerate(raw_headers)
                    if idx == emp_id_col or (idx < 3 and _norm_header(h) in fixed_ref_norms)
                }

            editable_header_idx_by_norm: Dict[str, int] = {}
            for idx, h in enumerate(raw_headers):
                nh = _norm_header(h)
                if not nh or idx in reserved_cols:
                    continue
                if nh not in editable_header_idx_by_norm:
                    editable_header_idx_by_norm[nh] = idx

            var_col_map: Dict[str, int] = {}
            matched_editable_cols: Set[int] = set()
            missing_required_cols: List[str] = []
            for vd in excel_vars:
                col_i = editable_header_idx_by_norm.get(_norm_header(vd["label"]))
                if col_i is None:
                    col_i = editable_header_idx_by_norm.get(_norm_header(vd["key"]))
                if col_i is not None:
                    var_col_map[vd["key"]] = col_i
                    matched_editable_cols.add(col_i)
                elif vd.get("required"):
                    missing_required_cols.append(vd["label"])

            # Reject any unknown / unconfigured Excel columns
            unknown_cols: List[str] = []
            for idx, h in enumerate(raw_headers):
                nh = _norm_header(h)
                if not nh or idx in reserved_cols:
                    continue
                if idx not in matched_editable_cols:
                    unknown_cols.append(str(h).strip())

            if unknown_cols:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown or unconfigured Excel column(s): {', '.join(unknown_cols)}",
                )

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
        finally:
            try:
                wb.close()
            except Exception:
                pass

        if not parsed_rows:
            raise HTTPException(status_code=400, detail="Workbook contains no data rows.")

        row_dicts: List[Dict[str, Any]] = []
        for row_num, row_vals in parsed_rows:
            raw_excel_vars: Dict[str, Any] = {}
            for vd in excel_vars:
                c_idx = var_col_map.get(vd["key"])
                raw_excel_vars[vd["key"]] = (
                    row_vals[c_idx] if (c_idx is not None and c_idx < len(row_vals)) else None
                )
            if is_bulk_contact_mode:
                raw_uname = row_vals[user_name_col] if (user_name_col is not None and user_name_col < len(row_vals)) else None
                raw_phone = row_vals[phone_number_col] if (phone_number_col is not None and phone_number_col < len(row_vals)) else None
                row_dicts.append(
                    {
                        "row_number": row_num,
                        "user_name": str(raw_uname).strip() if raw_uname is not None else "",
                        "phone_number": _coerce_phone_str(raw_phone),
                        "excel_variables": raw_excel_vars,
                    }
                )
            else:
                raw_eid = row_vals[emp_id_col] if (emp_id_col is not None and emp_id_col < len(row_vals)) else None
                eid = str(raw_eid).strip() if raw_eid is not None else ""
                row_dicts.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid or None,
                        "excel_variables": raw_excel_vars,
                    }
                )

        if is_bulk_contact_mode:
            all_rows, valid_targets, valid_preview, invalid_rows = self._validate_bulk_excel_rows(
                company_id=company_id,
                excel_vars=excel_vars,
                row_dicts=row_dicts,
                agent_row=agent_row,
            )
        else:
            all_rows, valid_targets, valid_preview, invalid_rows = self._validate_excel_row_dicts(
                company_id=company_id,
                user_id=user_id,
                is_developer=is_developer,
                is_company_admin=is_company_admin,
                excel_vars=excel_vars,
                row_dicts=row_dicts,
                agent_row=agent_row,
            )

        if not confirm:
            resolved_batch_name = (batch_name or "").strip() or (
                f"{camp.get('campaign_name') or 'Voice Survey'} Excel {datetime.now(_DEFAULT_APP_TIMEZONE).strftime('%Y-%m-%d %H%M')}"
            )
            batch_id = self._create_draft_excel_batch(
                target_company_id=company_id,
                user_id=user_id,
                camp=camp,
                sarvam_campaign_id=sarvam_campaign_id,
                batch_name=resolved_batch_name,
                original_filename=clean_filename,
                total_rows=len(parsed_rows),
                valid_targets=valid_targets,
                invalid_rows=invalid_rows,
            )
            return {
                "preview": True,
                "batch_id": batch_id,
                "campaign_id": str(camp["id"]),
                "campaign_name": camp.get("campaign_name"),
                "original_filename": clean_filename,
                "total_rows": len(parsed_rows),
                "valid_rows": len(valid_targets),
                "invalid_rows_count": len(invalid_rows),
                "rows": all_rows,
                "valid_records": valid_preview,
                "invalid_rows": invalid_rows,
                "can_submit": len(valid_targets) > 0,
            }

        if not valid_targets:
            raise HTTPException(
                status_code=400,
                detail="No valid employees found in workbook. Nothing was submitted to campaign cohort.",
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

    def _validate_excel_row_dicts(
        self,
        *,
        company_id: str,
        user_id: str,
        is_developer: bool,
        is_company_admin: bool,
        excel_vars: List[Dict[str, Any]],
        row_dicts: List[Dict[str, Any]],
        pre_seen_emp_ids: Optional[Set[str]] = None,
        agent_row: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Server-side validation of Excel rows against public.users, manager scope, and campaign input_variables."""
        candidate_ids = list(
            {
                str(r.get("employee_id") or "").strip()
                for r in row_dicts
                if r.get("employee_id") and str(r.get("employee_id")).strip()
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

        seen_emp_ids: Set[str] = set(pre_seen_emp_ids or set())
        all_rows: List[Dict[str, Any]] = []
        valid_targets: List[Dict[str, Any]] = []
        valid_preview: List[Dict[str, Any]] = []
        invalid_rows: List[Dict[str, Any]] = []

        for r in row_dicts:
            row_num = int(r.get("row_number") or 0)
            eid = str(r.get("employee_id") or "").strip()
            raw_vars = r.get("excel_variables") if isinstance(r.get("excel_variables"), dict) else {}

            def _serialize_raw_vars() -> Dict[str, Any]:
                out: Dict[str, Any] = {}
                for vd in excel_vars:
                    k = vd["key"]
                    val = raw_vars.get(k)
                    if isinstance(val, datetime):
                        out[k] = val.date().isoformat()
                    elif isinstance(val, date):
                        out[k] = val.isoformat()
                    elif isinstance(val, (str, int, float, bool)):
                        out[k] = val
                    elif val is not None:
                        out[k] = str(val)
                return out

            def _fail(
                reason: str,
                stage: str,
                *,
                emp_name: Optional[str] = None,
                masked_phone: Optional[str] = None,
                phone_valid: bool = False,
                phone_error: Optional[str] = None,
                dept_name: Optional[str] = None,
                field_errors: Optional[Dict[str, str]] = None,
            ) -> None:
                invalid_rows.append(
                    {"row_number": row_num, "employee_id": eid or None, "reason": reason, "stage": stage}
                )
                all_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": eid or None,
                        "name": emp_name,
                        "masked_phone": masked_phone,
                        "phone_valid": phone_valid,
                        "phone_error": phone_error,
                        "department_name": dept_name,
                        "excel_variables": _serialize_raw_vars(),
                        "status": "invalid",
                        "reason": reason,
                        "stage": stage,
                        "field_errors": field_errors or {},
                    }
                )

            if not eid:
                _fail("Missing employee_id", "identity")
                continue
            if eid in seen_emp_ids:
                _fail("Duplicate employee_id in upload", "duplicate")
                continue
            seen_emp_ids.add(eid)

            u = users_by_id.get(eid)
            if not u or str(u.get("company_id") or "") != company_id:
                _fail("Employee not found in company", "identity")
                continue

            emp_name = str(u.get("name") or "Employee")
            fn_obj = u.get("function") if isinstance(u.get("function"), dict) else {}
            sub_obj = u.get("sub_function") if isinstance(u.get("sub_function"), dict) else {}
            dept_name = str(fn_obj.get("function_name") or "") or None
            raw_phone = u.get("phone")
            norm_phone, phone_err = normalize_phone_e164(raw_phone)
            masked_ph = mask_phone_number(str(norm_phone or raw_phone or "")) if (norm_phone or raw_phone) else None

            if u.get("is_active") is False:
                _fail(
                    "Employee is inactive",
                    "identity",
                    emp_name=emp_name,
                    masked_phone=masked_ph,
                    phone_valid=norm_phone is not None,
                    phone_error=phone_err,
                    dept_name=dept_name,
                )
                continue

            if not self._is_employee_in_scope(
                u, user_id=user_id, company_wide=company_wide, auth_dept_ids=auth_dept_ids
            ):
                _fail(
                    "Employee outside manager scope",
                    "authorization",
                    emp_name=emp_name,
                    masked_phone=masked_ph,
                    phone_valid=norm_phone is not None,
                    phone_error=phone_err,
                    dept_name=dept_name,
                )
                continue

            if not norm_phone:
                reason_msg = f"{phone_err or 'Invalid phone number'}. Update phone number in Console -> Assign Sprints."
                _fail(
                    reason_msg,
                    "phone",
                    emp_name=emp_name,
                    masked_phone=masked_ph,
                    phone_valid=False,
                    phone_error=phone_err or "Invalid phone number",
                    dept_name=dept_name,
                )
                continue

            val_res = validate_campaign_input_variables(excel_vars, raw_vars)
            if not val_res["is_valid"]:
                field_errs = {e["field"]: e["message"] for e in val_res["errors"]}
                combined_reason = "; ".join(e["message"] for e in val_res["errors"])
                _fail(
                    combined_reason,
                    "variable_validation",
                    emp_name=emp_name,
                    masked_phone=masked_ph,
                    phone_valid=True,
                    dept_name=dept_name,
                    field_errors=field_errs,
                )
                continue
            excel_vals = val_res["validated_data"]

            target_info = {
                "user_id": eid,
                "name": emp_name,
                "email": u.get("email"),
                "phone": norm_phone,
                "department_id": str(u["function_id"]) if u.get("function_id") else None,
                "department_name": dept_name,
                "sub_department_name": str(sub_obj.get("sub_function_name") or "") or None,
                "manager_id": str(u["manager_id"]) if u.get("manager_id") else None,
            }
            target_info["app_variables"] = self._build_app_variables(
                excel_vars, target_info, company_id, excel_vars=excel_vals, agent_row=agent_row
            )
            valid_targets.append(target_info)
            preview_row = {
                "row_number": row_num,
                "employee_id": eid,
                "name": emp_name,
                "masked_phone": masked_ph,
                "phone_valid": True,
                "phone_error": None,
                "department_name": dept_name,
                "excel_variables": excel_vals,
                "status": "valid",
                "reason": None,
                "stage": None,
                "field_errors": {},
            }
            valid_preview.append(preview_row)
            all_rows.append(preview_row)

        return all_rows, valid_targets, valid_preview, invalid_rows

    def _validate_bulk_excel_rows(
        self,
        *,
        company_id: str,
        excel_vars: List[Dict[str, Any]],
        row_dicts: List[Dict[str, Any]],
        pre_seen_phones: Optional[Set[str]] = None,
        agent_row: Optional[Dict[str, Any]] = None,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
        """Validate bulk Excel rows with user_name, 10-digit phone_number, and optional campaign variables."""
        seen_phones: Set[str] = set(pre_seen_phones or set())
        all_rows: List[Dict[str, Any]] = []
        valid_targets: List[Dict[str, Any]] = []
        valid_preview: List[Dict[str, Any]] = []
        invalid_rows: List[Dict[str, Any]] = []

        for r in row_dicts:
            row_num = int(r.get("row_number") or 0)
            raw_name = str(r.get("user_name") or "").strip()
            raw_phone = _coerce_phone_str(r.get("phone_number"))
            raw_vars = r.get("excel_variables") if isinstance(r.get("excel_variables"), dict) else {}

            def _serialize_raw_vars() -> Dict[str, Any]:
                out: Dict[str, Any] = {}
                for vd in excel_vars:
                    k = vd["key"]
                    val = raw_vars.get(k)
                    if isinstance(val, datetime):
                        out[k] = val.date().isoformat()
                    elif isinstance(val, date):
                        out[k] = val.isoformat()
                    elif isinstance(val, (str, int, float, bool)):
                        out[k] = val
                    elif val is not None:
                        out[k] = str(val)
                return out

            def _fail(
                reason: str,
                stage: str,
                *,
                phone_valid: bool = False,
                phone_error: Optional[str] = None,
                masked_phone: Optional[str] = None,
                field_errors: Optional[Dict[str, str]] = None,
            ) -> None:
                invalid_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": None,
                        "user_name": raw_name or None,
                        "phone_number": raw_phone or None,
                        "reason": reason,
                        "stage": stage,
                    }
                )
                all_rows.append(
                    {
                        "row_number": row_num,
                        "employee_id": None,
                        "user_name": raw_name,
                        "phone_number": raw_phone,
                        "name": raw_name or None,
                        "masked_phone": masked_phone or (raw_phone or None),
                        "phone_valid": phone_valid,
                        "phone_error": phone_error,
                        "department_name": None,
                        "excel_variables": _serialize_raw_vars(),
                        "status": "invalid",
                        "reason": reason,
                        "stage": stage,
                        "field_errors": field_errors or {},
                    }
                )

            field_errs: Dict[str, str] = {}
            reasons: List[str] = []
            stage = "identity"

            if not raw_name:
                field_errs["user_name"] = "Missing user_name"
                reasons.append("Missing user_name")

            norm_phone, display_10, phone_err = validate_bulk_phone_10_digit(raw_phone)
            if phone_err:
                field_errs["phone_number"] = phone_err
                reasons.append(phone_err)
                if not raw_name:
                    stage = "identity"
                else:
                    stage = "phone"
            elif norm_phone in seen_phones:
                dup_msg = "Duplicate phone_number in upload"
                field_errs["phone_number"] = dup_msg
                reasons.append(dup_msg)
                stage = "duplicate"

            excel_vals: Dict[str, Any] = {}
            if excel_vars:
                val_res = validate_campaign_input_variables(excel_vars, raw_vars)
                if not val_res["is_valid"]:
                    for e in val_res["errors"]:
                        field_errs[e["field"]] = e["message"]
                        reasons.append(e["message"])
                    if not field_errs.get("user_name") and not field_errs.get("phone_number"):
                        stage = "variable_validation"
                else:
                    excel_vals = val_res["validated_data"]

            if reasons:
                _fail(
                    "; ".join(reasons),
                    stage,
                    phone_valid=norm_phone is not None,
                    phone_error=phone_err,
                    masked_phone=mask_phone_number(norm_phone) if norm_phone else (raw_phone or None),
                    field_errors=field_errs,
                )
                continue

            seen_phones.add(norm_phone)  # type: ignore[arg-type]
            target_info: Dict[str, Any] = {
                "user_id": None,
                "name": raw_name,
                "email": None,
                "phone": norm_phone,
                "department_id": None,
                "department_name": None,
                "sub_department_name": None,
                "manager_id": None,
            }
            target_info["app_variables"] = self._build_app_variables(
                excel_vars, target_info, company_id, excel_vars=excel_vals, agent_row=agent_row
            )
            valid_targets.append(target_info)
            masked_ph = mask_phone_number(str(norm_phone))
            preview_row = {
                "row_number": row_num,
                "employee_id": None,
                "user_name": raw_name,
                "phone_number": display_10,
                "name": raw_name,
                "masked_phone": masked_ph,
                "phone_valid": True,
                "phone_error": None,
                "department_name": None,
                "excel_variables": excel_vals,
                "status": "valid",
                "reason": None,
                "stage": None,
                "field_errors": {},
            }
            valid_preview.append(preview_row)
            all_rows.append(preview_row)

        return all_rows, valid_targets, valid_preview, invalid_rows

    @staticmethod
    def _build_locked_execution_row(
        *,
        batch_id: str,
        target_company_id: str,
        camp_id: str,
        sarvam_campaign_id: str,
        user_id: str,
        target: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Build a deterministic voiceagent_call_executions row."""
        exec_id = str(uuid4())
        uid_part = target["user_id"] if target.get("user_id") else exec_id
        user_identifier = f"lucid-call-{batch_id}-{uid_part}"
        app_vars = target.get("app_variables") or {}
        return {
            "id": exec_id,
            "company_id": target_company_id,
            "outbound_campaign_id": camp_id,
            "sarvam_campaign_id": sarvam_campaign_id,
            "batch_id": batch_id,
            "employee_user_id": target.get("user_id"),
            "department_id": target.get("department_id"),
            "department_name_snapshot": target.get("department_name"),
            "initiated_by_user_id": user_id,
            "recipient_name": target["name"],
            "recipient_phone": target["phone"],
            "user_identifier": user_identifier,
            "call_mode": "campaign_cohort",
            "retry_attempt": 0,
            "is_latest_attempt": True,
            "completion_status": "queued",
            "initial_agent_variables": app_vars or None,
        }

    def _create_draft_excel_batch(
        self,
        *,
        target_company_id: str,
        user_id: str,
        camp: Dict[str, Any],
        sarvam_campaign_id: str,
        batch_name: str,
        original_filename: str,
        total_rows: int,
        valid_targets: List[Dict[str, Any]],
        invalid_rows: List[Dict[str, Any]],
    ) -> str:
        """Persist a pending Excel batch and lock all initially valid rows in voiceagent_call_executions."""
        resolved_creator_id: Optional[str] = user_id
        try:
            u_comp = (
                supabase_admin.table("users")
                .select("company_id")
                .eq("user_id", user_id)
                .maybe_single()
                .execute()
            )
            if u_comp and u_comp.data and str(u_comp.data.get("company_id") or "") != target_company_id:
                resolved_creator_id = None
        except Exception:
            pass

        try:
            batch_insert = (
                supabase_admin.table("voiceagent_survey_batches")
                .insert(
                    {
                        "company_id": target_company_id,
                        "outbound_campaign_id": str(camp["id"]),
                        "created_by_user_id": resolved_creator_id,
                        "source_type": "excel_upload",
                        "department_id": None,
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

            if valid_targets:
                exec_rows = [
                    self._build_locked_execution_row(
                        batch_id=batch_id,
                        target_company_id=target_company_id,
                        camp_id=str(camp["id"]),
                        sarvam_campaign_id=sarvam_campaign_id,
                        user_id=user_id,
                        target=t,
                    )
                    for t in valid_targets
                ]
                supabase_admin.table("voiceagent_call_executions").insert(exec_rows).execute()
            return batch_id
        except Exception as exc:
            logger.exception("Failed to create draft Excel batch for campaign_id=%s", camp.get("id"))
            raise HTTPException(
                status_code=500,
                detail=f"Failed to persist Excel validation batch: {exc}",
            ) from exc

    @staticmethod
    def _load_pending_excel_batch(
        *,
        batch_id: str,
        company_id: str,
        campaign_id: str,
        user_id: str,
        is_company_admin: bool,
        is_developer: bool,
    ) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        """Load and authorize a pending Excel batch along with its locked execution rows."""
        b_resp = (
            supabase_admin.table("voiceagent_survey_batches")
            .select("*")
            .eq("id", batch_id)
            .maybe_single()
            .execute()
        )
        batch = b_resp.data if b_resp else None
        if not batch:
            raise HTTPException(status_code=404, detail="Excel batch not found.")
        if str(batch.get("company_id") or "") != company_id:
            raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another company.")
        if str(batch.get("outbound_campaign_id") or "") != campaign_id:
            raise HTTPException(status_code=400, detail="Batch does not belong to the selected campaign.")
        if not (is_developer or is_company_admin) and str(batch.get("created_by_user_id") or "") != user_id:
            raise HTTPException(status_code=403, detail="Forbidden: batch belongs to another user.")
        if str(batch.get("status") or "") != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Batch is already '{batch.get('status')}' and cannot be modified or re-submitted.",
            )

        ex_rows = (
            supabase_admin.table("voiceagent_call_executions")
            .select("*")
            .eq("batch_id", batch_id)
            .eq("company_id", company_id)
            .execute()
            .data
            or []
        )
        return batch, ex_rows

    def revalidate_excel_row(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        is_developer: bool = False,
        req: ExcelRevalidateRequest,
    ) -> Dict[str, Any]:
        """Revalidate a single edited Excel row against Lucid DB or bulk contact rules and campaign input_variables."""
        self._assert_can_initiate_calls(is_super_admin=is_super_admin, is_developer=is_developer)
        camp, agent_row, var_defs = self._verify_campaign_for_company(
            company_id=company_id,
            campaign_id=req.campaign_id,
            user_id=user_id,
            is_developer=is_developer,
            is_company_admin=is_company_admin,
        )
        excel_vars = var_defs or []

        sarvam_campaign_id = str(camp.get("sarvam_campaign_id") or "").strip()
        batch: Optional[Dict[str, Any]] = None
        locked_execs: List[Dict[str, Any]] = []
        locked_emp_ids: Set[str] = set()
        locked_phones: Set[str] = set()

        if req.batch_id:
            batch, locked_execs = self._load_pending_excel_batch(
                batch_id=req.batch_id,
                company_id=company_id,
                campaign_id=str(camp["id"]),
                user_id=user_id,
                is_company_admin=is_company_admin,
                is_developer=is_developer,
            )
            locked_emp_ids = {
                str(e.get("employee_user_id") or "").strip()
                for e in locked_execs
                if e.get("employee_user_id")
            }
            locked_phones = {
                str(e.get("recipient_phone") or "").strip()
                for e in locked_execs
                if e.get("recipient_phone")
            }
            req_eid = str(req.employee_id or "").strip()
            if req_eid and req_eid in locked_emp_ids:
                raise HTTPException(
                    status_code=409,
                    detail="Row is already validated and locked for this batch and cannot be modified.",
                )
            existing_invalid = batch.get("invalid_rows") if isinstance(batch.get("invalid_rows"), list) else []
            invalid_row_nums = {int(ir.get("row_number") or 0) for ir in existing_invalid if isinstance(ir, dict)}
            if invalid_row_nums and req.row_number not in invalid_row_nums:
                raise HTTPException(
                    status_code=409,
                    detail="Row is already validated and locked for this batch and cannot be modified.",
                )

        is_bulk_contact = not req.employee_id and (req.user_name is not None or req.phone_number is not None or not locked_emp_ids)
        if is_bulk_contact:
            pre_seen_phones = set(locked_phones)
            for p in req.existing_valid_phones:
                norm_p, _, _ = validate_bulk_phone_10_digit(p)
                if norm_p:
                    pre_seen_phones.add(norm_p)
            all_rows, valid_targets, _vp, _ir = self._validate_bulk_excel_rows(
                company_id=company_id,
                excel_vars=excel_vars,
                row_dicts=[
                    {
                        "row_number": req.row_number,
                        "user_name": req.user_name or "",
                        "phone_number": req.phone_number or "",
                        "excel_variables": req.excel_variables,
                    }
                ],
                pre_seen_phones=pre_seen_phones,
                agent_row=agent_row,
            )
        else:
            pre_seen = set(locked_emp_ids) | {
                str(eid).strip()
                for eid in req.existing_valid_employee_ids
                if str(eid).strip()
            }
            all_rows, valid_targets, _vp, _ir = self._validate_excel_row_dicts(
                company_id=company_id,
                user_id=user_id,
                is_developer=is_developer,
                is_company_admin=is_company_admin,
                excel_vars=excel_vars,
                row_dicts=[
                    {
                        "row_number": req.row_number,
                        "employee_id": req.employee_id,
                        "excel_variables": req.excel_variables,
                    }
                ],
                pre_seen_emp_ids=pre_seen,
                agent_row=agent_row,
            )
        result_row = all_rows[0]

        if batch is not None:
            existing_invalid = [
                dict(ir)
                for ir in (batch.get("invalid_rows") or [])
                if isinstance(ir, dict) and int(ir.get("row_number") or 0) != req.row_number
            ]
            if result_row["status"] == "valid" and valid_targets:
                new_exec = self._build_locked_execution_row(
                    batch_id=str(batch["id"]),
                    target_company_id=company_id,
                    camp_id=str(camp["id"]),
                    sarvam_campaign_id=sarvam_campaign_id,
                    user_id=user_id,
                    target=valid_targets[0],
                )
                try:
                    supabase_admin.table("voiceagent_call_executions").insert(new_exec).execute()
                except Exception as exc:
                    msg = str(exc).lower()
                    if "23505" in msg or "duplicate" in msg or "unique" in msg:
                        raise HTTPException(
                            status_code=409,
                            detail="Row is already validated and locked for this batch.",
                        ) from exc
                    raise
                supabase_admin.table("voiceagent_survey_batches").update(
                    {
                        "valid_rows": len(locked_execs) + 1,
                        "invalid_rows_count": len(existing_invalid),
                        "invalid_rows": existing_invalid,
                    }
                ).eq("id", str(batch["id"])).execute()
            else:
                updated_invalid = existing_invalid + [
                    {
                        "row_number": req.row_number,
                        "employee_id": result_row.get("employee_id"),
                        "reason": result_row.get("reason"),
                        "stage": result_row.get("stage"),
                    }
                ]
                supabase_admin.table("voiceagent_survey_batches").update(
                    {
                        "invalid_rows_count": len(updated_invalid),
                        "invalid_rows": updated_invalid,
                    }
                ).eq("id", str(batch["id"])).execute()

        return result_row

    async def submit_excel_rows(
        self,
        *,
        company_id: str,
        user_id: str,
        is_super_admin: bool,
        is_company_admin: bool,
        is_developer: bool = False,
        req: ExcelSubmitRequest,
    ) -> Dict[str, Any]:
        """Perform final server-side revalidation on persisted/submitted rows and submit valid ones to Sarvam."""
        self._assert_can_initiate_calls(is_super_admin=is_super_admin, is_developer=is_developer)

        dedupe_key = req.client_request_id or f"excel-submit:{company_id}:{user_id}:{req.campaign_id}"
        import time
        now_m = time.monotonic()
        if dedupe_key in _recent_survey_requests and (now_m - _recent_survey_requests[dedupe_key]) < _EXECUTE_COOLDOWN_SECONDS:
            raise HTTPException(
                status_code=429,
                detail="Duplicate or rapid submission detected. Please wait before re-submitting.",
            )
        _recent_survey_requests[dedupe_key] = now_m

        camp, agent_row, var_defs = self._verify_campaign_for_company(
            company_id=company_id,
            campaign_id=req.campaign_id,
            user_id=user_id,
            is_developer=is_developer,
            is_company_admin=is_company_admin,
        )
        excel_vars = var_defs or []
        camp_status = str(camp.get("campaign_status") or "unknown").lower()
        sarvam_campaign_id = str(camp.get("sarvam_campaign_id") or "").strip()
        if not sarvam_campaign_id or camp_status in _INELIGIBLE_COHORT_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Campaign '{camp.get('campaign_name')}' (status={camp_status}) is not eligible for cohort streaming.",
            )

        if req.batch_id:
            batch, locked_execs = self._load_pending_excel_batch(
                batch_id=req.batch_id,
                company_id=company_id,
                campaign_id=str(camp["id"]),
                user_id=user_id,
                is_company_admin=is_company_admin,
                is_developer=is_developer,
            )
            if any(ex.get("cohort_id") for ex in locked_execs):
                raise HTTPException(status_code=409, detail="Batch cohort has already been submitted.")
            if not locked_execs:
                raise HTTPException(
                    status_code=400,
                    detail="No valid recipients remain in batch. Nothing was submitted to campaign cohort.",
                )

            emp_execs = [ex for ex in locked_execs if ex.get("employee_user_id")]
            bulk_execs = [ex for ex in locked_execs if not ex.get("employee_user_id")]

            verified_by_uid: Dict[str, Dict[str, Any]] = {}
            extra_invalid: List[Dict[str, Any]] = []
            if emp_execs:
                persisted_row_dicts = [
                    {
                        "row_number": idx + 1,
                        "employee_id": ex.get("employee_user_id"),
                        "excel_variables": {
                            k: v
                            for k, v in (ex.get("initial_agent_variables") or {}).items()
                            if k not in ("name", "department")
                        },
                    }
                    for idx, ex in enumerate(emp_execs)
                ]
                _all_rows, verified_targets, _vp, extra_invalid = self._validate_excel_row_dicts(
                    company_id=company_id,
                    user_id=user_id,
                    is_developer=is_developer,
                    is_company_admin=is_company_admin,
                    excel_vars=excel_vars,
                    row_dicts=persisted_row_dicts,
                )
                verified_by_uid = {t["user_id"]: t for t in verified_targets}

            execs_to_submit: List[Dict[str, Any]] = []
            for ex in emp_execs:
                uid = str(ex.get("employee_user_id") or "")
                vt = verified_by_uid.get(uid)
                if vt:
                    supabase_admin.table("voiceagent_call_executions").update(
                        {
                            "recipient_name": vt["name"],
                            "recipient_phone": vt["phone"],
                            "initial_agent_variables": vt.get("app_variables") or None,
                        }
                    ).eq("id", str(ex["id"])).execute()
                    ex_copy = dict(ex)
                    ex_copy["recipient_name"] = vt["name"]
                    ex_copy["recipient_phone"] = vt["phone"]
                    ex_copy["initial_agent_variables"] = vt.get("app_variables") or None
                    execs_to_submit.append(ex_copy)
                else:
                    supabase_admin.table("voiceagent_call_executions").update(
                        {"completion_status": "failed", "failure_reason": "Failed final server-side validation"}
                    ).eq("id", str(ex["id"])).execute()

            if bulk_execs:
                bulk_row_dicts = []
                for idx, ex in enumerate(bulk_execs):
                    raw_ph = str(ex.get("recipient_phone") or "")
                    ten_digit = raw_ph[3:] if raw_ph.startswith("+91") and len(raw_ph) == 13 else raw_ph
                    bulk_row_dicts.append(
                        {
                            "row_number": idx + 1,
                            "user_name": ex.get("recipient_name") or "",
                            "phone_number": ten_digit,
                            "excel_variables": {
                                k: v
                                for k, v in (ex.get("initial_agent_variables") or {}).items()
                                if k not in ("name", "department")
                            },
                        }
                    )
                _b_all, bulk_verified, _b_vp, bulk_invalid = self._validate_bulk_excel_rows(
                    company_id=company_id,
                    excel_vars=excel_vars,
                    row_dicts=bulk_row_dicts,
                    agent_row=agent_row,
                )
                extra_invalid.extend(bulk_invalid)
                bulk_by_phone = {t["phone"]: t for t in bulk_verified}
                for ex in bulk_execs:
                    bt = bulk_by_phone.get(str(ex.get("recipient_phone") or ""))
                    if bt:
                        supabase_admin.table("voiceagent_call_executions").update(
                            {"initial_agent_variables": bt.get("app_variables") or None}
                        ).eq("id", str(ex["id"])).execute()
                        ex_copy = dict(ex)
                        ex_copy["initial_agent_variables"] = bt.get("app_variables") or None
                        execs_to_submit.append(ex_copy)
                    else:
                        supabase_admin.table("voiceagent_call_executions").update(
                            {"completion_status": "failed", "failure_reason": "Failed final server-side validation"}
                        ).eq("id", str(ex["id"])).execute()

            if not execs_to_submit:
                raise HTTPException(
                    status_code=400,
                    detail="No valid recipients remain after final server validation. Nothing was submitted to campaign cohort.",
                )

            existing_invalid = batch.get("invalid_rows") if isinstance(batch.get("invalid_rows"), list) else []
            combined_invalid = list(existing_invalid) + extra_invalid
            batch_id = str(batch["id"])
            resolved_batch_name = (req.batch_name or "").strip() or str(batch.get("batch_name") or "Voice Survey Excel")
            total_rows = int(batch.get("total_rows") or (len(execs_to_submit) + len(combined_invalid)))
            return await self._stream_executions_to_sarvam(
                batch_id=batch_id,
                batch_name=resolved_batch_name,
                target_company_id=company_id,
                user_id=user_id,
                camp=camp,
                sarvam_campaign_id=sarvam_campaign_id,
                source_type="excel_upload",
                total_rows=total_rows,
                execution_rows=execs_to_submit,
                invalid_rows=combined_invalid,
            )

        if not req.rows:
            raise HTTPException(status_code=400, detail="No rows provided for submission.")

        has_bulk_rows = any(not r.employee_id for r in req.rows)
        if has_bulk_rows:
            row_dicts = [
                {
                    "row_number": r.row_number,
                    "user_name": r.user_name or "",
                    "phone_number": r.phone_number or "",
                    "excel_variables": r.excel_variables,
                }
                for r in req.rows
            ]
            _all_rows, valid_targets, _valid_preview, invalid_rows = self._validate_bulk_excel_rows(
                company_id=company_id,
                excel_vars=excel_vars,
                row_dicts=row_dicts,
                agent_row=agent_row,
            )
        else:
            row_dicts = [
                {
                    "row_number": r.row_number,
                    "employee_id": r.employee_id,
                    "excel_variables": r.excel_variables,
                }
                for r in req.rows
            ]
            _all_rows, valid_targets, _valid_preview, invalid_rows = self._validate_excel_row_dicts(
                company_id=company_id,
                user_id=user_id,
                is_developer=is_developer,
                is_company_admin=is_company_admin,
                excel_vars=excel_vars,
                row_dicts=row_dicts,
                agent_row=agent_row,
            )

        if not valid_targets:
            raise HTTPException(
                status_code=400,
                detail="No valid recipients remain after final server validation. Nothing was submitted to Sarvam.",
            )

        resolved_batch_name = (req.batch_name or "").strip() or (
            f"{camp.get('campaign_name') or 'Voice Survey'} Excel {datetime.now(_DEFAULT_APP_TIMEZONE).strftime('%Y-%m-%d %H%M')}"
        )
        return await self._persist_and_submit_batch(
            target_company_id=company_id,
            user_id=user_id,
            camp=camp,
            sarvam_campaign_id=sarvam_campaign_id,
            source_type="excel_upload",
            department_id=None,
            batch_name=resolved_batch_name,
            original_filename=(req.original_filename or "upload.xlsx").strip(),
            total_rows=len(req.rows),
            valid_targets=valid_targets,
            invalid_rows=invalid_rows,
        )

    async def _stream_executions_to_sarvam(
        self,
        *,
        batch_id: str,
        batch_name: str,
        target_company_id: str,
        user_id: str,
        camp: Dict[str, Any],
        sarvam_campaign_id: str,
        source_type: str,
        total_rows: int,
        execution_rows: List[Dict[str, Any]],
        invalid_rows: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Stream pre-persisted voiceagent_call_executions rows to Sarvam in chunks <= 1000."""
        cohort_ids: List[str] = []
        accepted_count = 0
        failed_count = 0
        chunk_errors: List[str] = []

        for idx in range(0, len(execution_rows), _COHORT_CHUNK_SIZE):
            chunk = execution_rows[idx : idx + _COHORT_CHUNK_SIZE]
            chunk_name = (
                batch_name
                if len(execution_rows) <= _COHORT_CHUNK_SIZE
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
                                    "failure_reason": str(ur.get("reason") or "Rejected during cohort submission")[:500],
                                }
                            ).eq("id", rej_exec_id).execute()

                accepted_count += len(chunk) - chunk_rejected
                failed_count += chunk_rejected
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
            {
                "status": final_batch_status,
                "valid_rows": accepted_count,
                "invalid_rows_count": len(invalid_rows),
                "invalid_rows": invalid_rows,
            }
        ).eq("id", batch_id).execute()

        if accepted_count == 0:
            raise HTTPException(
                status_code=502,
                detail=f"Campaign cohort submission rejected: {'; '.join(chunk_errors) or 'All recipients were rejected'}",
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
