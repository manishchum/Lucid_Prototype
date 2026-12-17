from __future__ import annotations

from datetime import datetime, timezone
import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple
from uuid import uuid4

from fastapi import HTTPException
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
_recent_survey_requests: Dict[str, float] = {}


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
        if not agent_row or not isinstance(agent_row.get("agent_config"), dict):
            return None
        cfg = agent_row["agent_config"]
        for key in ("app_variables", "input_variables", "variables", "user_variables"):
            val = cfg.get(key)
            if isinstance(val, dict):
                return {str(k) for k in val.keys()}
            if isinstance(val, list):
                names: Set[str] = set()
                for item in val:
                    if isinstance(item, str) and item.strip():
                        names.add(item.strip())
                    elif isinstance(item, dict) and item.get("name"):
                        names.add(str(item["name"]).strip())
                if names:
                    return names
        return None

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
                if str(u.get("manager_id") or "") == user_id
                or (u.get("function_id") and str(u["function_id"]) in auth_dept_ids)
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
                    "configured_input_variables": sorted(self._extract_agent_input_variable_names(agent) or []),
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
        req: SurveyExecuteRequest,
    ) -> Dict[str, Any]:
        if req.company_id != company_id and not is_super_admin:
            raise HTTPException(status_code=403, detail="Forbidden: cross-company execution denied.")
        target_company_id = req.company_id if is_super_admin else company_id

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

        # Verify campaign exists & is assigned to target_company_id
        camp_resp = (
            supabase_admin.table("outbound_campaigns")
            .select("*")
            .eq("id", req.campaign_id)
            .eq("is_active", True)
            .maybe_single()
            .execute()
        )
        camp = camp_resp.data if camp_resp else None
        if not camp:
            raise HTTPException(status_code=404, detail="Selected campaign not found.")
        if not is_super_admin:
            acc = (
                supabase_admin.table("voice_agent_access")
                .select("id")
                .eq("company_id", target_company_id)
                .eq("campaign_id", str(camp["id"]))
                .eq("access_type", "company")
                .eq("is_active", True)
                .maybe_single()
                .execute()
            )
            if not (acc and acc.data):
                raise HTTPException(status_code=403, detail="Campaign is not assigned to this company.")

        camp_status = str(camp.get("campaign_status") or "unknown").lower()
        sarvam_campaign_id = str(camp.get("sarvam_campaign_id") or "").strip()
        if not sarvam_campaign_id or camp_status in _INELIGIBLE_COHORT_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Campaign '{camp.get('campaign_name')}' (status={camp_status}) is not eligible for cohort streaming.",
            )

        # Fetch agent input variable allowlist
        agent_row = None
        if camp.get("outbound_agent_id"):
            a_resp = (
                supabase_admin.table("outbound_agents")
                .select("id, external_agent_name, agent_config")
                .eq("id", str(camp["outbound_agent_id"]))
                .maybe_single()
                .execute()
            )
            agent_row = a_resp.data if a_resp else None
        allowed_vars = self._extract_agent_input_variable_names(agent_row)

        # Resolve & authorize selected employees
        company_wide, auth_dept_ids = self._get_manager_scope(
            company_id=target_company_id,
            user_id=user_id,
            is_super_admin=is_super_admin,
            is_company_admin=is_company_admin,
        )
        unique_emp_ids = list(dict.fromkeys(str(eid).strip() for eid in req.employee_ids if str(eid).strip()))
        u_resp = (
            supabase_admin.table("users")
            .select("user_id, name, phone, company_id, function_id, manager_id, is_active, function:function(function_name)")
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
            if not company_wide:
                in_scope = (
                    str(u.get("manager_id") or "") == user_id
                    or (u.get("function_id") and str(u["function_id"]) in auth_dept_ids)
                )
                if not in_scope:
                    invalid_rows.append({"employee_id": eid, "name": u.get("name"), "reason": "Employee outside manager scope"})
                    continue
            norm_phone, phone_err = normalize_phone_e164(u.get("phone"))
            if not norm_phone:
                invalid_rows.append({"employee_id": eid, "name": u.get("name"), "reason": phone_err or "Invalid phone"})
                continue
            fn_obj = u.get("function") if isinstance(u.get("function"), dict) else {}
            valid_targets.append(
                {
                    "user_id": eid,
                    "name": str(u.get("name") or "Employee"),
                    "phone": norm_phone,
                    "department_id": str(u["function_id"]) if u.get("function_id") else None,
                    "department_name": str(fn_obj.get("function_name") or "") or None,
                }
            )

        if not valid_targets:
            raise HTTPException(
                status_code=400,
                detail="No contactable employees selected. Check phone numbers and authorization scope.",
            )

        batch_name = (req.batch_name or "").strip() or (
            f"{camp.get('campaign_name') or 'Voice Survey'} — {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}"
        )
        source_type = "department" if req.department_id else "manual_bulk"

        batch_insert = (
            supabase_admin.table("voiceagent_survey_batches")
            .insert(
                {
                    "company_id": target_company_id,
                    "outbound_campaign_id": str(camp["id"]),
                    "created_by_user_id": user_id,
                    "source_type": source_type,
                    "department_id": req.department_id,
                    "batch_name": batch_name,
                    "total_rows": len(unique_emp_ids),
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

        # Create one execution record per valid employee BEFORE cohort dispatch
        execution_rows_to_insert: List[Dict[str, Any]] = []
        for t in valid_targets:
            exec_id = str(uuid4())
            user_identifier = f"lucid-call-{exec_id}"
            candidate_vars = {
                "employee_name": t["name"],
                "lucid_user_id": t["user_id"],
                "company_id": target_company_id,
            }
            if t["department_id"]:
                candidate_vars["department_id"] = t["department_id"]
            if allowed_vars is not None:
                app_vars = {k: v for k, v in candidate_vars.items() if k in allowed_vars}
            else:
                app_vars = {}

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

        # Chunk into <= 1000 users per Sarvam cohorts/stream call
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
            for ex in chunk:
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
                accepted_count += len(chunk)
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
                            "status": "success",
                            "metadata": sanitize_provider_payload(
                                {"batch_id": batch_id, "cohort_name": chunk_name, "recipient_count": len(chunk)}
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
                detail=f"Sarvam rejected cohort submission: {'; '.join(chunk_errors)}",
            )

        return {
            "batch_id": batch_id,
            "batch_name": batch_name,
            "campaign_id": str(camp["id"]),
            "sarvam_campaign_id": sarvam_campaign_id,
            "campaign_name": camp.get("campaign_name"),
            "total_recipients": len(unique_emp_ids),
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
