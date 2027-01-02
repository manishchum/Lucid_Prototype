from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
from typing import Any, Dict, List, Literal, Optional, Tuple
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from evaluations.evaluator import VoiceCallEvaluator
from evaluations.models import (
    CalibrationRecord,
    DeterministicCheckResult,
    EvaluationProfile,
    FailureFinding,
    HumanMetricReview,
    InteractionEvaluationResult,
    MetricResult,
    MetricRuleConfig,
)
from evaluations.services.calibration_service import CalibrationService
from evaluations.services.evaluation_result_service import EvaluationResultService
from evaluations.services.evaluation_service import EvaluationService
from evaluations.simulator import run_adversarial_simulation
from evaluations.transcript_adapter import TranscriptAdapter
from services.voice.sarvam_service import SarvamService
from utils.auth import (
    RequestAuth,
    get_effective_company_id,
    get_request_auth_required,
    require_addon,
)
from utils.db.permissions import check_user_permission
from utils.supabase_client import supabase_admin

_addon_dep = require_addon("voice_agent")

router = APIRouter(
    prefix="/api/voice/evaluations",
    tags=["Voice Agent Evaluations"],
)


class EvaluationTriggerRequest(BaseModel):
    interaction_id: Optional[str] = None
    interaction_ids: Optional[List[str]] = None
    app_id: Optional[str] = None
    campaign_id: Optional[str] = None
    start_datetime: Optional[str] = None
    end_datetime: Optional[str] = None
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0)
    selection_mode: Literal["latest", "unevaluated_only", "batch_offset", "random_sample", "even_spread"] = "unevaluated_only"
    sample_percent: Optional[float] = Field(default=None, gt=0, le=100)
    force_rerun: bool = False
    profile: Optional[EvaluationProfile] = None


async def _get_eval_admin_ctx(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    company_id: str = Depends(get_effective_company_id),
) -> Tuple[str, str]:
    """Ensure caller is a developer (voice evaluations are developer-only and not company-gated)."""
    user_id = str(auth_ctx.user_id)
    if await check_user_permission(user_id, "developer"):
        return company_id, user_id

    raise HTTPException(status_code=403, detail="Developer privileges required for voice evaluations.")


async def _run_eval_background(payload: Dict[str, Any]) -> None:
    svc = EvaluationService()
    profile = EvaluationProfile(**payload["profile"]) if payload.get("profile") else None
    run_id = payload.get("run_id")
    try:
        if payload.get("interaction_id"):
            await svc.evaluate_single(
                interaction_id=payload["interaction_id"],
                app_id=payload.get("app_id"),
                company_id=payload["company_id"],
                profile=profile,
                force_rerun=payload.get("force_rerun", False),
                initiated_by_user_id=payload.get("initiated_by_user_id"),
                run_id=run_id,
            )
        elif payload.get("interaction_ids"):
            await svc.evaluate_batch(
                interaction_ids=payload["interaction_ids"],
                app_id=payload.get("app_id"),
                company_id=payload["company_id"],
                profile=profile,
                force_rerun=payload.get("force_rerun", False),
                initiated_by_user_id=payload.get("initiated_by_user_id"),
                run_id=run_id,
            )
        elif payload.get("campaign_id") and payload.get("app_id"):
            await svc.evaluate_campaign_calls(
                app_id=payload["app_id"],
                campaign_id=payload["campaign_id"],
                limit=payload.get("limit", 30),
                company_id=payload["company_id"],
                profile=profile,
                force_rerun=payload.get("force_rerun", False),
                initiated_by_user_id=payload.get("initiated_by_user_id"),
                run_id=run_id,
                start_datetime=payload.get("start_datetime"),
                end_datetime=payload.get("end_datetime"),
                selection_mode=payload.get("selection_mode", "unevaluated_only"),
                offset=payload.get("offset", 0),
                sample_percent=payload.get("sample_percent"),
            )
        elif payload.get("app_id"):
            await svc.evaluate_agent_calls(
                app_id=payload["app_id"],
                limit=payload.get("limit", 30),
                company_id=payload["company_id"],
                profile=profile,
                force_rerun=payload.get("force_rerun", False),
                initiated_by_user_id=payload.get("initiated_by_user_id"),
                run_id=run_id,
                start_datetime=payload.get("start_datetime"),
                end_datetime=payload.get("end_datetime"),
                selection_mode=payload.get("selection_mode", "unevaluated_only"),
                offset=payload.get("offset", 0),
                sample_percent=payload.get("sample_percent"),
            )
    except Exception as exc:
        logging.getLogger(__name__).exception("Voice evaluation run_id=%s failed", run_id)
        if run_id:
            try:
                supabase_admin.table("voice_evaluation_runs").update(
                    {
                        "status": "failed",
                        "error_message": f"{type(exc).__name__}: {str(exc)[:300]}",
                        "completed_at": datetime.now(timezone.utc).isoformat(),
                    }
                ).eq("id", run_id).execute()
            except Exception:
                pass
        raise


def _group_metric_rows_to_interactions(rows: List[Dict[str, Any]]) -> List[InteractionEvaluationResult]:
    """Reconstruct InteractionEvaluationResult objects from flat per-metric DB rows, preserving each run_id as a distinct version."""
    grouped: Dict[Tuple[str, str, str, str], List[Dict[str, Any]]] = defaultdict(list)
    for row in rows:
        key = (
            str(row.get("run_id") or row.get("evaluated_at") or ""),
            str(row.get("interaction_id") or ""),
            str(row.get("profile_name") or ""),
            str(row.get("profile_version") or ""),
        )
        grouped[key].append(row)

    results: List[InteractionEvaluationResult] = []
    for (_, _, _, _), grp in grouped.items():
        first = grp[0]
        metric_results = [
            MetricResult(
                metric_name=str(r.get("metric_name") or ""),
                score=float(r["score"]) if r.get("score") is not None else None,
                threshold=float(r.get("threshold") or 0.7),
                passed=r.get("passed"),
                status=(
                    "INCONCLUSIVE"
                    if r.get("inconclusive")
                    else ("PASS" if r.get("passed") is True else ("FAIL" if r.get("passed") is False else "ERROR"))
                ),
                inconclusive=bool(r.get("inconclusive")),
                confidence=float(r.get("confidence") or 1.0),
                reason=str(r.get("reason") or ""),
                evidence=list(r.get("evidence") or []),
                error=r.get("error_message"),
            )
            for r in grp
        ]
        det_checks = [DeterministicCheckResult(**c) for c in (first.get("deterministic_checks") or []) if isinstance(c, dict)]
        findings = [FailureFinding(**f) for f in (first.get("findings") or []) if isinstance(f, dict)]
        decision = first.get("decision") or (
            "PASS" if first.get("overall_passed") is True else ("FAIL" if first.get("overall_passed") is False else "INCONCLUSIVE")
        )
        results.append(
            InteractionEvaluationResult(
                interaction_id=str(first.get("interaction_id") or ""),
                execution_id=first.get("execution_id"),
                company_id=first.get("company_id"),
                agent_id=first.get("agent_id"),
                agent_name=first.get("agent_id"),
                campaign_id=first.get("campaign_id"),
                campaign_name=first.get("campaign_id"),
                profile_name=str(first.get("profile_name") or "lucid_voice_default"),
                profile_version=str(first.get("profile_version") or "2.0.0"),
                evaluator_version=str(first.get("evaluator_version") or "2.0.0"),
                judge_model=str(first.get("judge_model") or "gemini-2.5-flash"),
                status=first.get("status") or "completed",
                decision=decision,
                overall_passed=first.get("overall_passed"),
                confidence=float(first.get("confidence") or 1.0),
                early_disconnect=bool(first.get("early_disconnect")),
                deterministic_passed=bool(first.get("deterministic_passed", True)),
                deterministic_checks=det_checks,
                metric_results=metric_results,
                findings=findings,
                review_reasons=list(first.get("review_reasons") or []),
                critical_violations=list(first.get("critical_violations") or []),
                skipped_questions=list(first.get("skipped_questions") or []),
                error_message=first.get("error_message"),
                evaluated_at=first.get("evaluated_at") or datetime.now(timezone.utc),
            )
        )
    return results


def _compute_overall_score(res: InteractionEvaluationResult) -> Optional[float]:
    scores = [m.score for m in res.metric_results if m.score is not None and not m.inconclusive]
    if not scores:
        return None
    return round(sum(scores) / len(scores), 4)


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _extract_call_dt_from_iid(interaction_id: Optional[str]) -> Optional[datetime]:
    if not interaction_id:
        return None
    import re as _re_dt
    m = _re_dt.match(r"^(\d{4})(\d{2})(\d{2})/[^-]+-(\d{2}):(\d{2}):(\d{2})-", str(interaction_id))
    if not m:
        return None
    try:
        return datetime(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)),
            int(m.group(6)),
            tzinfo=timezone.utc,
        )
    except Exception:
        return None


def _safe_query_eval_results(
    *,
    company_id: str,
    agent_id: Optional[str] = None,
    campaign_id: Optional[str] = None,
    decision: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    search: Optional[str] = None,
) -> List[Dict[str, Any]]:
    try:
        q = supabase_admin.table("voice_evaluation_results").select("*")
        if agent_id and agent_id != "all":
            q = q.eq("agent_id", agent_id)
        if campaign_id and campaign_id != "all":
            q = q.eq("campaign_id", campaign_id)
        if decision and decision != "all":
            q = q.eq("decision", decision)
        if search and search.strip():
            q = q.ilike("interaction_id", f"%{search.strip()}%")
        resp = q.order("evaluated_at", desc=True).limit(2000).execute()
        rows = resp.data or []
    except Exception:
        return []

    dt_from = _parse_iso_dt(date_from)
    dt_to = _parse_iso_dt(date_to)
    if not dt_from and not dt_to:
        return rows

    # Resolve call timestamp for rows without YYYYMMDD interaction_id prefix
    missing_iids = [
        str(r.get("interaction_id") or "")
        for r in rows
        if r.get("interaction_id") and _extract_call_dt_from_iid(r.get("interaction_id")) is None
    ]
    exec_ts_by_iid: Dict[str, datetime] = {}
    if missing_iids:
        try:
            ex_rows = (
                supabase_admin.table("voiceagent_call_executions")
                .select("interaction_id, executed_at, created_at")
                .in_("interaction_id", list(dict.fromkeys(missing_iids)))
                .execute()
                .data
                or []
            )
            for ex in ex_rows:
                ei = str(ex.get("interaction_id") or "")
                parsed_ex = _parse_iso_dt(ex.get("executed_at") or ex.get("created_at"))
                if ei and parsed_ex:
                    exec_ts_by_iid[ei] = parsed_ex
        except Exception:
            pass

    filtered: List[Dict[str, Any]] = []
    for r in rows:
        iid = str(r.get("interaction_id") or "")
        call_dt = (
            _extract_call_dt_from_iid(iid)
            or exec_ts_by_iid.get(iid)
            or _parse_iso_dt(r.get("evaluated_at"))
        )
        if call_dt is None:
            continue
        if dt_from and call_dt < dt_from:
            continue
        if dt_to and call_dt > dt_to:
            continue
        filtered.append(r)

    return filtered


def _compute_run_fingerprint(company_id: str, body: EvaluationTriggerRequest) -> str:
    payload = {
        "company_id": company_id,
        "interaction_id": body.interaction_id,
        "interaction_ids": sorted(body.interaction_ids) if body.interaction_ids else None,
        "app_id": body.app_id,
        "campaign_id": body.campaign_id,
        "start_datetime": body.start_datetime,
        "end_datetime": body.end_datetime,
        "limit": body.limit,
        "offset": body.offset,
        "selection_mode": body.selection_mode,
        "sample_percent": body.sample_percent,
        "profile_name": body.profile.name if body.profile else "lucid_voice_default",
        "profile_version": body.profile.version if body.profile else "2.0.0",
    }
    raw = json.dumps(payload, sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _reconcile_stale_run(run_row: Dict[str, Any], stale_minutes: int = 15) -> Dict[str, Any]:
    """Mark a pending/running run as failed if it exceeded the worker timeout window."""
    if run_row.get("status") not in ("pending", "running"):
        return run_row
    ts_raw = run_row.get("started_at") or run_row.get("created_at")
    if not ts_raw:
        return run_row
    try:
        ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
        if ts.tzinfo is None:
            ts = ts.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - ts > timedelta(minutes=stale_minutes):
            now_iso = datetime.now(timezone.utc).isoformat()
            msg = "Job timed out or worker terminated before completion."
            supabase_admin.table("voice_evaluation_runs").update(
                {"status": "failed", "error_message": msg, "completed_at": now_iso}
            ).eq("id", run_row["id"]).execute()
            return {**run_row, "status": "failed", "error_message": msg, "completed_at": now_iso}
    except Exception:
        pass
    return run_row


@router.get("/preview-batch")
async def preview_evaluation_batch(
    app_id: str,
    campaign_id: Optional[str] = None,
    start_datetime: Optional[str] = None,
    end_datetime: Optional[str] = None,
    profile_name: str = "lucid_voice_default",
    profile_version: str = "2.0.0",
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Return total eligible, already-evaluated, unevaluated counts, campaign breakdown, and 100-call batch windows."""
    _company_id, _ = ctx
    adapter = TranscriptAdapter()
    svc = EvaluationService()

    eligible = await adapter.list_eligible_interactions(
        app_id=app_id,
        campaign_id=campaign_id or None,
        start_datetime=start_datetime or None,
        end_datetime=end_datetime or None,
    )
    evaluated_ids = svc._get_evaluated_interaction_ids(
        profile_name=profile_name,
        profile_version=profile_version,
    )

    by_campaign: Dict[str, Dict[str, int]] = {}
    already_evaluated = 0
    for it in eligible:
        iid = str(it.get("interaction_id") or it.get("id") or "").strip()
        cid = str(it.get("campaign_id") or "unassigned")
        bucket = by_campaign.setdefault(cid, {"total_eligible": 0, "already_evaluated": 0, "unevaluated": 0})
        bucket["total_eligible"] += 1
        if iid in evaluated_ids:
            already_evaluated += 1
            bucket["already_evaluated"] += 1
        else:
            bucket["unevaluated"] += 1

    total_eligible = len(eligible)
    unevaluated = max(0, total_eligible - already_evaluated)

    batch_size = 100
    batches: List[Dict[str, Any]] = []
    for start in range(0, total_eligible, batch_size):
        end = min(total_eligible, start + batch_size)
        slice_items = eligible[start:end]
        slice_eval = sum(
            1 for it in slice_items if str(it.get("interaction_id") or it.get("id") or "").strip() in evaluated_ids
        )
        batches.append(
            {
                "batch_index": (start // batch_size) + 1,
                "label": f"Batch {(start // batch_size) + 1} (Calls {start + 1}–{end})",
                "offset": start,
                "limit": end - start,
                "already_evaluated": slice_eval,
                "unevaluated": (end - start) - slice_eval,
            }
        )

    return {
        "total_eligible": total_eligible,
        "already_evaluated": already_evaluated,
        "unevaluated": unevaluated,
        "campaigns": [
            {"campaign_id": cid, **counts}
            for cid, counts in by_campaign.items()
        ],
        "batches": batches,
    }


@router.post("/runs")
async def trigger_evaluation_run(
    body: EvaluationTriggerRequest,
    background_tasks: BackgroundTasks,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Queue an asynchronous DeepEval evaluation run (single, batch, agent, or campaign)."""
    company_id, user_id = ctx
    if not any([body.interaction_id, body.interaction_ids, body.app_id]):
        raise HTTPException(
            status_code=400,
            detail="Provide interaction_id, interaction_ids, or app_id (with optional campaign_id).",
        )

    fingerprint = _compute_run_fingerprint(company_id, body)
    # Duplicate active-run guard using exact scope fingerprint (allows concurrent independent date/call batches)
    try:
        active_resp = (
            supabase_admin.table("voice_evaluation_runs")
            .select("id, status, summary_json, started_at, created_at")
            .eq("company_id", company_id)
            .in_("status", ["pending", "running"])
            .limit(50)
            .execute()
        )
        for active_row in active_resp.data or []:
            reconciled = _reconcile_stale_run(active_row)
            if reconciled.get("status") not in ("pending", "running"):
                continue
            meta = reconciled.get("summary_json") if isinstance(reconciled.get("summary_json"), dict) else {}
            if meta.get("request_fingerprint") == fingerprint:
                raise HTTPException(
                    status_code=409,
                    detail=f"An identical evaluation run ({reconciled['id']}) is already {reconciled['status']}.",
                )
    except HTTPException:
        raise
    except Exception:
        pass

    run_id = str(uuid4())
    prof_name = body.profile.name if body.profile else "lucid_voice_default"
    prof_ver = body.profile.version if body.profile else "2.0.0"
    trigger_type = (
        "single_interaction"
        if body.interaction_id
        else ("manual_batch" if body.interaction_ids else ("campaign_batch" if body.campaign_id else "agent_batch"))
    )

    try:
        supabase_admin.table("voice_evaluation_runs").insert(
            {
                "id": run_id,
                "company_id": company_id,
                "agent_id": body.app_id,
                "campaign_id": body.campaign_id,
                "profile_name": prof_name,
                "profile_version": prof_ver,
                "judge_model": "gemini-2.5-flash",
                "trigger_type": trigger_type,
                "status": "pending",
                "total_interactions": len(body.interaction_ids) if body.interaction_ids else (1 if body.interaction_id else body.limit),
                "summary_json": {"request_fingerprint": fingerprint},
                "initiated_by_user_id": user_id,
            }
        ).execute()
    except Exception as exc:
        logging.getLogger(__name__).exception("Failed to insert voice_evaluation_runs row run_id=%s", run_id)
        raise HTTPException(
            status_code=500,
            detail=f"Failed to persist evaluation run (ensure voice evaluation migrations are applied): {exc}",
        ) from exc
    job_payload = {
        "run_id": run_id,
        "company_id": company_id,
        "initiated_by_user_id": user_id,
        "interaction_id": body.interaction_id,
        "interaction_ids": body.interaction_ids,
        "app_id": body.app_id,
        "campaign_id": body.campaign_id,
        "start_datetime": body.start_datetime,
        "end_datetime": body.end_datetime,
        "limit": body.limit,
        "offset": body.offset,
        "selection_mode": body.selection_mode,
        "sample_percent": body.sample_percent,
        "force_rerun": body.force_rerun,
        "profile": body.profile.model_dump(mode="json") if body.profile else None,
    }

    enqueued_via = "background_tasks"
    try:
        from utils.arq_client import enqueue_arq_job

        await enqueue_arq_job("run_voice_evaluation_job", job_payload)
        enqueued_via = "arq"
    except Exception:
        background_tasks.add_task(_run_eval_background, job_payload)

    return {
        "ok": True,
        "run_id": run_id,
        "status": "pending",
        "dispatch": enqueued_via,
    }


@router.get("/runs")
async def list_evaluation_runs(
    limit: int = Query(default=20, ge=1, le=100),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    company_id, _ = ctx
    try:
        resp = (
            supabase_admin.table("voice_evaluation_runs")
            .select("*")
            .order("created_at", desc=True)
            .limit(limit)
            .execute()
        )
        return {"runs": resp.data or []}
    except Exception:
        return {"runs": []}


@router.get("/runs/{run_id}")
async def get_evaluation_run(
    run_id: str,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    company_id, _ = ctx
    try:
        run_resp = (
            supabase_admin.table("voice_evaluation_runs")
            .select("*")
            .eq("id", run_id)
            .limit(1)
            .execute()
        )
    except Exception:
        raise HTTPException(status_code=404, detail="Evaluation run not found.")
    if not run_resp.data:
        raise HTTPException(status_code=404, detail="Evaluation run not found.")
    results_resp = (
        supabase_admin.table("voice_evaluation_results")
        .select("*")
        .eq("run_id", run_id)
        .order("evaluated_at", desc=True)
        .execute()
    )
    return {
        "run": _reconcile_stale_run(run_resp.data[0]),
        "results": results_resp.data or [],
    }


@router.get("/results")
async def list_evaluation_results(
    agent_id: Optional[str] = Query(default=None),
    campaign_id: Optional[str] = Query(default=None),
    decision: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    sort_by: str = Query(default="evaluated_at"),
    sort_dir: str = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """List saved interaction evaluations with filtering, sorting, and pagination."""
    company_id, _ = ctx
    search_term = (search or "").strip()
    raw_rows = _safe_query_eval_results(
        company_id=company_id,
        agent_id=agent_id,
        campaign_id=campaign_id,
        decision=decision,
        date_from=date_from,
        date_to=date_to,
        search=None,
    )
    grouped = _group_metric_rows_to_interactions(raw_rows)

    # Keep latest version per interaction_id for the main list
    latest_by_id: Dict[str, InteractionEvaluationResult] = {}
    for item in grouped:
        prev = latest_by_id.get(item.interaction_id)
        if not prev or item.evaluated_at > prev.evaluated_at:
            latest_by_id[item.interaction_id] = item

    items = list(latest_by_id.values())
    reverse = sort_dir.lower() != "asc"

    if sort_by == "score":
        items.sort(key=lambda r: _compute_overall_score(r) or -1.0, reverse=reverse)
    elif sort_by == "decision":
        items.sort(key=lambda r: r.decision, reverse=reverse)
    elif sort_by == "agent_id":
        items.sort(key=lambda r: r.agent_id or "", reverse=reverse)
    else:
        items.sort(key=lambda r: r.evaluated_at, reverse=reverse)

    start = (page - 1) * page_size
    if search_term:
        target_rows = items
    else:
        total = len(items)
        paged = items[start : start + page_size]
        target_rows = paged
    paged_ids = [r.interaction_id for r in target_rows]

    # Enrich target_rows with user_name, duration_seconds, and call_at from DB, sync logs, Sarvam, then users table
    meta_by_id: Dict[str, Dict[str, Any]] = {}
    phone_by_id: Dict[str, str] = {}
    if paged_ids:
        # 1. voiceagent_call_executions by interaction_id
        emp_uid_by_iid: Dict[str, str] = {}
        try:
            ex_resp = (
                supabase_admin.table("voiceagent_call_executions")
                .select("interaction_id, employee_user_id, user_identifier, recipient_name, recipient_phone, duration_seconds, final_agent_variables, output_agent_variables, executed_at, created_at")
                .in_("interaction_id", paged_ids)
                .execute()
            )
            for ex in ex_resp.data or []:
                iid = str(ex.get("interaction_id") or "")
                if not iid:
                    continue
                emp_uid = str(ex.get("employee_user_id") or ex.get("user_identifier") or "").strip()
                if emp_uid:
                    emp_uid_by_iid[iid] = emp_uid
                uname = ex.get("recipient_name")
                for var_field in ("final_agent_variables", "output_agent_variables"):
                    if uname:
                        break
                    v_obj = ex.get(var_field) or {}
                    if isinstance(v_obj, str):
                        try:
                            v_obj = json.loads(v_obj)
                        except Exception:
                            v_obj = {}
                    if isinstance(v_obj, dict):
                        for k in ("user_name", "candidate_name", "full_name", "customer_name", "recipient_name", "name"):
                            if v_obj.get(k):
                                uname = v_obj.get(k)
                                break
                ex_ph = str(ex.get("recipient_phone") or "").strip()
                if ex_ph and iid not in phone_by_id:
                    phone_by_id[iid] = ex_ph
                dur = ex.get("duration_seconds")
                call_ts = ex.get("executed_at") or ex.get("created_at")
                meta_by_id[iid] = {
                    "user_name": str(uname).strip() if uname else None,
                    "duration_seconds": float(dur) if dur is not None else None,
                    "call_at": str(call_ts) if call_ts else None,
                }
        except Exception as exc:
            logging.getLogger(__name__).debug("voiceagent_call_executions enrichment skipped: %s", exc)

        # 2. voice_agent_sync_logs by interaction_id (has metadata.user_name, user_contact, duration_seconds)
        try:
            sync_resp = (
                supabase_admin.table("voice_agent_sync_logs")
                .select("interaction_id, metadata, created_at")
                .in_("interaction_id", paged_ids)
                .order("created_at", desc=True)
                .execute()
            )
            for lg in sync_resp.data or []:
                iid = str(lg.get("interaction_id") or "").strip()
                if not iid:
                    continue
                lg_meta = lg.get("metadata") if isinstance(lg.get("metadata"), dict) else {}
                uname = None
                for k in ("user_name", "candidate_name", "full_name", "customer_name", "recipient_name", "name"):
                    if lg_meta.get(k):
                        uname = str(lg_meta.get(k)).strip()
                        break
                if not uname:
                    for var_key in ("final_agent_variables", "output_agent_variables", "initial_agent_variables", "input_agent_variables"):
                        nested_vars = lg_meta.get(var_key)
                        if isinstance(nested_vars, dict):
                            for k in ("user_name", "candidate_name", "full_name", "customer_name", "recipient_name", "name"):
                                if nested_vars.get(k):
                                    uname = str(nested_vars.get(k)).strip()
                                    break
                        if uname:
                            break
                ph = str(lg_meta.get("user_contact") or lg_meta.get("user_phone_number") or "").strip()
                if ph and iid not in phone_by_id:
                    phone_by_id[iid] = ph
                dur_raw = lg_meta.get("duration_seconds") or lg_meta.get("duration")
                dur_val = float(dur_raw) if dur_raw is not None else None
                call_ts = lg_meta.get("attempted_at") or lg.get("created_at")
                existing = meta_by_id.get(iid, {})
                meta_by_id[iid] = {
                    "user_name": existing.get("user_name") or uname,
                    "duration_seconds": existing.get("duration_seconds")
                    if existing.get("duration_seconds") is not None
                    else dur_val,
                    "call_at": existing.get("call_at") or (str(call_ts) if call_ts else None),
                }
        except Exception:
            pass

        # 3. Fallback to Sarvam list_interactions for historical calls missing duration/call_at/user_name/phone
        missing_agent_ids = {
            r.agent_id
            for r in target_rows
            if r.agent_id
            and (
                r.interaction_id not in meta_by_id
                or meta_by_id[r.interaction_id].get("duration_seconds") is None
                or meta_by_id[r.interaction_id].get("call_at") is None
                or meta_by_id[r.interaction_id].get("user_name") is None
                or r.interaction_id not in phone_by_id
            )
        }
        if missing_agent_ids:
            sarvam = SarvamService()
            for aid in missing_agent_ids:
                try:
                    res = await sarvam.list_interactions(app_id=aid, limit=100)
                    for it in res.get("items") or []:
                        iid = str(it.get("interaction_id") or it.get("id") or "")
                        if not iid or iid not in paged_ids:
                            continue
                        dur_raw = it.get("duration_in_seconds") or it.get("duration")
                        dur_val = float(dur_raw) if dur_raw is not None else None
                        uname = None
                        for var_key in (
                            "final_agent_variables",
                            "output_agent_variables",
                            "initial_agent_variables",
                            "input_agent_variables",
                        ):
                            vars_obj = it.get(var_key)
                            if isinstance(vars_obj, dict):
                                for k in ("user_name", "candidate_name", "full_name", "customer_name", "recipient_name", "name"):
                                    if vars_obj.get(k):
                                        uname = str(vars_obj.get(k)).strip()
                                        break
                            if uname:
                                break
                        call_ts = (
                            it.get("transaction_start_time")
                            or it.get("start_time")
                            or it.get("created_at")
                        )
                        sarvam_ph = str(it.get("user_contact") or it.get("user_phone_number") or "").strip()
                        if sarvam_ph and iid not in phone_by_id:
                            phone_by_id[iid] = sarvam_ph
                        existing = meta_by_id.get(iid, {})
                        meta_by_id[iid] = {
                            "user_name": existing.get("user_name") or uname or None,
                            "duration_seconds": existing.get("duration_seconds")
                            if existing.get("duration_seconds") is not None
                            else dur_val,
                            "call_at": existing.get("call_at") or (str(call_ts) if call_ts else None),
                        }
                except Exception:
                    continue

        # 4. Lookup recipient_name by phone in voiceagent_call_executions for rows still missing user_name
        missing_phone_iids = [
            iid for iid in paged_ids if not meta_by_id.get(iid, {}).get("user_name") and iid in phone_by_id
        ]
        if missing_phone_iids:
            try:
                import re as _re_ph
                candidate_phones = set()
                digits_by_iid: Dict[str, str] = {}
                for iid in missing_phone_iids:
                    raw_ph = phone_by_id[iid]
                    candidate_phones.add(raw_ph)
                    digits = _re_ph.sub(r"\D", "", raw_ph)
                    if len(digits) == 12 and digits.startswith("91"):
                        digits = digits[2:]
                    if len(digits) == 10:
                        candidate_phones.add(digits)
                        candidate_phones.add(f"91{digits}")
                        candidate_phones.add(f"+91{digits}")
                    digits_by_iid[iid] = digits
                ph_rows = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select("recipient_phone, user_identifier, recipient_name, created_at")
                    .eq("company_id", company_id)
                    .in_("recipient_phone", list(candidate_phones))
                    .not_.is_("recipient_name", "null")
                    .order("created_at", desc=True)
                    .limit(200)
                    .execute()
                    .data
                    or []
                )
                if not ph_rows:
                    # Fallback without company_id filter in case super-admin is viewing cross-company calls
                    ph_rows = (
                        supabase_admin.table("voiceagent_call_executions")
                        .select("recipient_phone, user_identifier, recipient_name, created_at")
                        .in_("recipient_phone", list(candidate_phones))
                        .not_.is_("recipient_name", "null")
                        .order("created_at", desc=True)
                        .limit(200)
                        .execute()
                        .data
                        or []
                    )
                uid_ph_rows = (
                    supabase_admin.table("voiceagent_call_executions")
                    .select("recipient_phone, user_identifier, recipient_name, created_at")
                    .eq("company_id", company_id)
                    .in_("user_identifier", list(candidate_phones))
                    .not_.is_("recipient_name", "null")
                    .order("created_at", desc=True)
                    .limit(200)
                    .execute()
                    .data
                    or []
                )
                name_by_digits: Dict[str, str] = {}
                for pr in [*ph_rows, *uid_ph_rows]:
                    rn = str(pr.get("recipient_name") or "").strip()
                    raw_p = str(pr.get("recipient_phone") or pr.get("user_identifier") or "")
                    d_ph = _re_ph.sub(r"\D", "", raw_p)
                    if len(d_ph) == 12 and d_ph.startswith("91"):
                        d_ph = d_ph[2:]
                    if rn and d_ph and d_ph not in name_by_digits:
                        name_by_digits[d_ph] = rn
                for iid in missing_phone_iids:
                    matched_name = name_by_digits.get(digits_by_iid.get(iid, ""))
                    if matched_name:
                        existing = meta_by_id.get(iid, {})
                        existing["user_name"] = matched_name
                        meta_by_id[iid] = existing
            except Exception as exc:
                logging.getLogger(__name__).warning("voiceagent_call_executions phone lookup failed: %s", exc)

    # 5. Match against company users table by employee_user_id or normalized phone
    still_missing = [iid for iid in paged_ids if not (meta_by_id.get(iid) or {}).get("user_name")]
    if still_missing:
        try:
            import re as _re_u
            u_rows = (
                supabase_admin.table("users")
                .select("user_id, name, phone")
                .eq("company_id", company_id)
                .limit(2000)
                .execute()
                .data
                or []
            )
            name_by_uid: Dict[str, str] = {}
            name_by_u_phone: Dict[str, str] = {}
            for u in u_rows:
                un = str(u.get("name") or "").strip()
                if not un:
                    continue
                uid = str(u.get("user_id") or "").strip()
                if uid:
                    name_by_uid[uid] = un
                up = _re_u.sub(r"\D", "", str(u.get("phone") or ""))
                if len(up) == 12 and up.startswith("91"):
                    up = up[2:]
                if len(up) >= 10:
                    name_by_u_phone[up[-10:]] = un
            for iid in still_missing:
                matched = name_by_uid.get(emp_uid_by_iid.get(iid, ""))
                if not matched and iid in phone_by_id:
                    pd = _re_u.sub(r"\D", "", phone_by_id[iid])
                    if len(pd) == 12 and pd.startswith("91"):
                        pd = pd[2:]
                    if len(pd) >= 10:
                        matched = name_by_u_phone.get(pd[-10:])
                if matched:
                    existing = meta_by_id.get(iid, {})
                    existing["user_name"] = matched
                    meta_by_id[iid] = existing
        except Exception as exc:
            logging.getLogger(__name__).debug("users table enrichment skipped: %s", exc)

    # Fall back to phone number if no human name was found anywhere
    for iid in paged_ids:
        existing = meta_by_id.get(iid)
        if existing and not existing.get("user_name") and phone_by_id.get(iid):
            existing["user_name"] = phone_by_id[iid]
        elif not existing and phone_by_id.get(iid):
            meta_by_id[iid] = {"user_name": phone_by_id[iid]}

    if search_term:
        import re as _re_s
        q_lower = search_term.lower()
        q_digits = _re_s.sub(r"\D", "", search_term)

        def _matches_search(row: InteractionEvaluationResult) -> bool:
            iid = row.interaction_id or ""
            if q_lower in iid.lower():
                return True
            uname = str((meta_by_id.get(iid) or {}).get("user_name") or "")
            if q_lower in uname.lower():
                return True
            ph = phone_by_id.get(iid, "")
            if ph and q_lower in ph.lower():
                return True
            if q_digits and len(q_digits) >= 3:
                ph_digits = _re_s.sub(r"\D", "", ph)
                if q_digits in ph_digits:
                    return True
            return False

        items = [r for r in items if _matches_search(r)]
        total = len(items)
        paged = items[start : start + page_size]

    import re as _re
    _iid_ts_re = _re.compile(r"^(\d{4})(\d{2})(\d{2})/[^-]+-(\d{2}:\d{2}:\d{2})-")

    serialized = []
    for r in paged:
        d = r.model_dump(mode="json")
        d["overall_score"] = _compute_overall_score(r)
        meta = meta_by_id.get(r.interaction_id, {})
        fallback_uname = None
        for chk in r.deterministic_checks or []:
            ext_vars = (chk.details or {}).get("extracted_variables")
            if isinstance(ext_vars, dict):
                fallback_uname = ext_vars.get("user_name") or ext_vars.get("name")
                if fallback_uname:
                    break
        call_at = meta.get("call_at")
        if not call_at:
            m = _iid_ts_re.match(r.interaction_id or "")
            if m:
                call_at = f"{m.group(1)}-{m.group(2)}-{m.group(3)}T{m.group(4)}Z"
        d["user_name"] = meta.get("user_name") or (str(fallback_uname).strip() if fallback_uname else None)
        d["duration_seconds"] = meta.get("duration_seconds")
        d["call_at"] = call_at
        serialized.append(d)

    return {
        "items": serialized,
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": max(1, (total + page_size - 1) // page_size),
    }


@router.get("/recording/{interaction_id:path}")
async def get_interaction_recording_audio(
    interaction_id: str,
    app_id: Optional[str] = Query(default=None),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Response:
    """Proxy call recording audio from Sarvam for historical or non-cached calls."""
    _company_id, _ = ctx
    resolved_app_id = app_id

    if not resolved_app_id:
        try:
            row_resp = (
                supabase_admin.table("voice_evaluation_results")
                .select("agent_id")
                .eq("interaction_id", interaction_id)
                .limit(1)
                .execute()
            )
            if row_resp.data:
                resolved_app_id = row_resp.data[0].get("agent_id")
        except Exception:
            resolved_app_id = None

    if not resolved_app_id:
        try:
            ex_resp = (
                supabase_admin.table("voiceagent_call_executions")
                .select("sarvam_campaign_id")
                .eq("interaction_id", interaction_id)
                .limit(1)
                .execute()
            )
            if ex_resp.data and ex_resp.data[0].get("sarvam_campaign_id"):
                camp_resp = (
                    supabase_admin.table("voiceagent_campaigns")
                    .select("sarvam_agent_id")
                    .eq("id", ex_resp.data[0]["sarvam_campaign_id"])
                    .limit(1)
                    .execute()
                )
                if camp_resp.data:
                    resolved_app_id = camp_resp.data[0].get("sarvam_agent_id")
        except Exception:
            resolved_app_id = None

    if not resolved_app_id:
        raise HTTPException(status_code=404, detail="Agent app_id not found for recording.")

    try:
        audio_bytes = await SarvamService().get_interaction_recording(
            app_id=resolved_app_id,
            interaction_id=interaction_id,
        )
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Sarvam recording fetch failed for interaction_id=%s: %s", interaction_id, exc
        )
        raise HTTPException(status_code=404, detail="Recording not available.")

    if not audio_bytes:
        raise HTTPException(status_code=404, detail="Recording not found.")

    media_type = "audio/wav"
    if audio_bytes.startswith(b"ID3") or audio_bytes[:2] == b"\xff\xfb":
        media_type = "audio/mpeg"
    elif audio_bytes.startswith(b"OggS"):
        media_type = "audio/ogg"

    return Response(content=audio_bytes, media_type=media_type)


@router.get("/results/{interaction_id:path}")
async def get_interaction_evaluation_detail(
    interaction_id: str,
    app_id: Optional[str] = Query(default=None),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Return latest evaluation, historical versions for comparison, and sanitized transcript."""
    company_id, _ = ctx
    try:
        resp = (
            supabase_admin.table("voice_evaluation_results")
            .select("*")
            .eq("interaction_id", interaction_id)
            .order("evaluated_at", desc=True)
            .execute()
        )
        raw_rows = resp.data or []
    except Exception:
        raw_rows = []

    versions = _group_metric_rows_to_interactions(raw_rows)
    versions.sort(key=lambda r: r.evaluated_at, reverse=True)
    if not versions:
        raise HTTPException(status_code=404, detail="Evaluation not found for this interaction.")

    latest = versions[0]
    resolved_app_id = app_id or latest.agent_id

    turns: List[Dict[str, Any]] = []
    duration_seconds: Optional[float] = None
    call_summary: Optional[str] = None
    extracted_variables: Dict[str, Any] = {}
    try:
        conv = await TranscriptAdapter().load_interaction(
            interaction_id=interaction_id,
            app_id=resolved_app_id,
            company_id=company_id,
        )
        turns = [t.model_dump(mode="json") for t in conv.turns]
        duration_seconds = conv.duration_seconds
        call_summary = conv.call_summary
        extracted_variables = conv.extracted_variables or {}
    except Exception:
        turns = []

    signed_recording_url: Optional[str] = None
    try:
        rec_resp = (
            supabase_admin.table("voiceagent_call_executions")
            .select("recording_storage_path, recording_url")
            .eq("interaction_id", interaction_id)
            .limit(1)
            .execute()
        )
        rec_row = (rec_resp.data or [None])[0]
        if rec_row:
            if rec_row.get("recording_storage_path"):
                signed = supabase_admin.storage.from_("voice-recordings").create_signed_url(
                    str(rec_row["recording_storage_path"]), 300
                )
                signed_recording_url = (signed or {}).get("signedURL") or (signed or {}).get("signedUrl")
            elif rec_row.get("recording_url"):
                signed_recording_url = str(rec_row["recording_url"])
    except Exception as exc:
        logging.getLogger(__name__).warning(
            "Failed to resolve recording URL for interaction_id=%s: %s", interaction_id, exc
        )

    serialized_versions = []
    for v in versions:
        d = v.model_dump(mode="json")
        d["overall_score"] = _compute_overall_score(v)
        serialized_versions.append(d)

    return {
        "latest": serialized_versions[0],
        "versions": serialized_versions,
        "transcript": turns,
        "duration_seconds": duration_seconds,
        "call_summary": call_summary,
        "extracted_variables": extracted_variables,
        "signed_recording_url": signed_recording_url,
    }


@router.get("/summary")
async def get_evaluation_summary(
    agent_id: Optional[str] = Query(default=None),
    campaign_id: Optional[str] = Query(default=None),
    date_from: Optional[str] = Query(default=None),
    date_to: Optional[str] = Query(default=None),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Return aggregated overview, metric performance, critical findings, and root-cause analysis."""
    company_id, _ = ctx
    raw_rows = _safe_query_eval_results(
        company_id=company_id,
        agent_id=agent_id,
        campaign_id=campaign_id,
        date_from=date_from,
        date_to=date_to,
    )
    grouped = _group_metric_rows_to_interactions(raw_rows)
    latest_by_id: Dict[str, InteractionEvaluationResult] = {}
    for item in grouped:
        prev = latest_by_id.get(item.interaction_id)
        if not prev or item.evaluated_at > prev.evaluated_at:
            latest_by_id[item.interaction_id] = item

    active_metrics = EvaluationService.load_metrics_from_db(company_id=company_id, active_only=True)
    active_metric_names = {m.metric_name for m in active_metrics}
    summary = EvaluationResultService.summarize(
        list(latest_by_id.values()),
        active_metric_names=active_metric_names,
    )
    return summary.model_dump(mode="json")


class CalibrationSubmitRequest(BaseModel):
    interaction_id: str
    evaluator_version: str = "2.0.0"
    metric_reviews: List[HumanMetricReview]
    overall_human_decision: Optional[str] = None


@router.post("/calibrations")
async def submit_calibration_review(
    body: CalibrationSubmitRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Submit a human calibration review for an evaluated voice interaction."""
    company_id, user_id = ctx
    rec = CalibrationService.submit_review(
        CalibrationRecord(
            interaction_id=body.interaction_id,
            company_id=company_id,
            evaluator_version=body.evaluator_version,
            reviewer_id=user_id,
            metric_reviews=body.metric_reviews,
            overall_human_decision=body.overall_human_decision,
        )
    )
    return {"ok": True, "calibration": rec.model_dump(mode="json")}


@router.get("/calibrations")
async def get_calibration_report(
    evaluator_version: str = Query(default="2.0.0"),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Return saved human calibration reviews and computed agreement / FP / FN report."""
    company_id, _ = ctx
    try:
        cal_resp = (
            supabase_admin.table("voice_evaluation_calibrations")
            .select("*")
            .order("created_at", desc=True)
            .limit(200)
            .execute()
        )
        cal_rows = cal_resp.data or []
    except Exception:
        cal_rows = []

    cal_records = [CalibrationRecord(**r) for r in cal_rows]
    raw_rows = _safe_query_eval_results(company_id=company_id)
    eval_results = _group_metric_rows_to_interactions(raw_rows)
    report = CalibrationService.compute_calibration_report(
        eval_results=eval_results,
        calibration_records=cal_records,
        evaluator_version=evaluator_version,
    )
    auto_decisions: Dict[str, Dict[str, Any]] = {}
    for ev in eval_results:
        ev_ts = ev.evaluated_at.isoformat() if ev.evaluated_at else ""
        prev = auto_decisions.get(ev.interaction_id)
        if not prev or ev_ts > prev["evaluated_at"]:
            auto_decisions[ev.interaction_id] = {
                "decision": ev.decision,
                "overall_score": _compute_overall_score(ev),
                "evaluated_at": ev_ts,
            }

    return {
        "report": report.model_dump(mode="json"),
        "calibrations": [c.model_dump(mode="json") for c in cal_records],
        "auto_decisions": auto_decisions,
    }


class ProfileUpsertRequest(BaseModel):
    name: str
    version: str = "1.0.0"
    agent_id: Optional[str] = None
    campaign_id: Optional[str] = None
    agent_prompt: Optional[str] = None
    guardrails: List[str] = Field(default_factory=list)
    required_questions: List[str] = Field(default_factory=list)
    expected_flow_steps: List[str] = Field(default_factory=list)
    language_requirements: Optional[str] = None
    summary_required_fields: List[str] = Field(default_factory=lambda: ["call_summary"])
    thresholds: Dict[str, float] = Field(default_factory=dict)
    judge_provider: Optional[Literal["gemini", "openai", "anthropic", "litellm"]] = None
    judge_model: Optional[str] = None
    metrics_config: List[MetricRuleConfig] = Field(default_factory=list)
    is_active: bool = True


@router.get("/profiles")
async def list_evaluation_profiles(
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Return configured evaluation profiles for the company plus the default global baseline."""
    company_id, _ = ctx
    profiles: List[Dict[str, Any]] = []
    try:
        resp = (
            supabase_admin.table("voice_evaluation_profiles")
            .select("*")
            .eq("company_id", company_id)
            .order("updated_at", desc=True)
            .execute()
        )
        profiles = resp.data or []
    except Exception:
        profiles = []

    base_profile = EvaluationProfile()
    base_profile.metrics_config = EvaluationService.load_metrics_from_db(
        company_id=company_id,
        active_only=True,
    )
    base_profile.thresholds = {m.metric_name: m.threshold for m in base_profile.metrics_config}
    default_profile = base_profile.model_dump(mode="json")
    return {
        "default_profile": default_profile,
        "profiles": profiles,
    }


@router.post("/profiles")
async def create_evaluation_profile(
    body: ProfileUpsertRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Create a new DB-driven evaluation profile with custom metrics, prompts, thresholds, and on/off toggles."""
    company_id, user_id = ctx
    merged_thresholds = {**body.thresholds}
    for m in body.metrics_config:
        merged_thresholds[m.metric_name] = m.threshold

    row = {
        "company_id": company_id,
        "name": body.name.strip(),
        "version": body.version.strip() or "1.0.0",
        "agent_id": body.agent_id,
        "campaign_id": body.campaign_id,
        "agent_prompt": body.agent_prompt,
        "guardrails": body.guardrails,
        "required_questions": body.required_questions,
        "expected_flow_steps": body.expected_flow_steps,
        "language_requirements": body.language_requirements,
        "summary_required_fields": body.summary_required_fields,
        "thresholds": merged_thresholds,
        "judge_provider": body.judge_provider,
        "judge_model": body.judge_model,
        "metrics_config": [m.model_dump(mode="json") for m in body.metrics_config],
        "is_active": body.is_active,
        "created_by": user_id,
    }
    try:
        resp = supabase_admin.table("voice_evaluation_profiles").insert(row).execute()
        created = (resp.data or [row])[0]
        return {"ok": True, "profile": created}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to create profile: {exc}") from exc


@router.put("/profiles/{profile_id}")
async def update_evaluation_profile(
    profile_id: str,
    body: ProfileUpsertRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Update an existing DB evaluation profile (toggle metrics on/off, edit prompts or thresholds, add rules)."""
    company_id, _ = ctx
    merged_thresholds = {**body.thresholds}
    for m in body.metrics_config:
        merged_thresholds[m.metric_name] = m.threshold

    updates = {
        "name": body.name.strip(),
        "version": body.version.strip() or "1.0.0",
        "agent_id": body.agent_id,
        "campaign_id": body.campaign_id,
        "agent_prompt": body.agent_prompt,
        "guardrails": body.guardrails,
        "required_questions": body.required_questions,
        "expected_flow_steps": body.expected_flow_steps,
        "language_requirements": body.language_requirements,
        "summary_required_fields": body.summary_required_fields,
        "thresholds": merged_thresholds,
        "judge_provider": body.judge_provider,
        "judge_model": body.judge_model,
        "metrics_config": [m.model_dump(mode="json") for m in body.metrics_config],
        "is_active": body.is_active,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        resp = (
            supabase_admin.table("voice_evaluation_profiles")
            .update(updates)
            .eq("id", profile_id)
            .eq("company_id", company_id)
            .execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail="Profile not found.")
        return {"ok": True, "profile": resp.data[0]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update profile: {exc}") from exc


@router.delete("/profiles/{profile_id}")
async def delete_evaluation_profile(
    profile_id: str,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Delete a custom evaluation profile from voice_evaluation_profiles."""
    company_id, _ = ctx
    try:
        supabase_admin.table("voice_evaluation_profiles").delete().eq("id", profile_id).eq("company_id", company_id).execute()
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to delete profile: {exc}") from exc


class MetricUpsertRequest(BaseModel):
    metric_name: str
    display_name: str
    description: Optional[str] = None
    evaluator_type: Literal["llm_transcript", "summary_comparison", "audio"] = "llm_transcript"
    prompt: str
    threshold: float = Field(default=0.7, ge=0.0, le=1.0)
    blocking: bool = True
    severity_on_fail: Literal["critical", "high", "medium", "low"] = "medium"
    failure_category: str = "custom_rule_violation"
    sort_order: int = 0
    judge_provider: Optional[Literal["gemini", "openai", "anthropic", "litellm"]] = None
    judge_model: Optional[str] = None
    is_active: bool = True


@router.get("/metrics")
async def list_evaluation_metrics(
    active_only: bool = Query(default=False),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """List DB-configured evaluation metrics from voice_evaluation_metrics."""
    company_id, _ = ctx
    metrics = EvaluationService.load_metrics_from_db(company_id=company_id, active_only=active_only)
    return {"metrics": [m.model_dump(mode="json") for m in metrics]}


@router.post("/metrics")
async def create_evaluation_metric(
    body: MetricUpsertRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Create a new DB-driven evaluation metric in voice_evaluation_metrics."""
    company_id, _ = ctx
    row = {
        "company_id": company_id,
        "metric_name": body.metric_name.strip(),
        "display_name": body.display_name.strip(),
        "description": body.description,
        "evaluator_type": body.evaluator_type,
        "prompt": body.prompt.strip(),
        "threshold": body.threshold,
        "blocking": body.blocking,
        "severity_on_fail": body.severity_on_fail,
        "failure_category": body.failure_category.strip() or "custom_rule_violation",
        "sort_order": body.sort_order,
        "judge_provider": body.judge_provider,
        "judge_model": body.judge_model,
        "is_active": body.is_active,
    }
    try:
        resp = supabase_admin.table("voice_evaluation_metrics").insert(row).execute()
        return {"ok": True, "metric": (resp.data or [row])[0]}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to create metric: {exc}") from exc


@router.put("/metrics/{metric_id}")
async def update_evaluation_metric(
    metric_id: str,
    body: MetricUpsertRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Update a DB-driven evaluation metric in voice_evaluation_metrics."""
    company_id, _ = ctx
    updates = {
        "metric_name": body.metric_name.strip(),
        "display_name": body.display_name.strip(),
        "description": body.description,
        "evaluator_type": body.evaluator_type,
        "prompt": body.prompt.strip(),
        "threshold": body.threshold,
        "blocking": body.blocking,
        "severity_on_fail": body.severity_on_fail,
        "failure_category": body.failure_category.strip() or "custom_rule_violation",
        "sort_order": body.sort_order,
        "judge_provider": body.judge_provider,
        "judge_model": body.judge_model,
        "is_active": body.is_active,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    try:
        resp = (
            supabase_admin.table("voice_evaluation_metrics")
            .update(updates)
            .eq("id", metric_id)
            .or_(f"company_id.eq.{company_id},company_id.is.null")
            .execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail="Metric not found.")
        return {"ok": True, "metric": resp.data[0]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update metric: {exc}") from exc


@router.patch("/metrics/{metric_id}/toggle")
async def toggle_evaluation_metric(
    metric_id: str,
    is_active: bool = Query(...),
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Toggle is_active for a metric in voice_evaluation_metrics."""
    company_id, _ = ctx
    try:
        resp = (
            supabase_admin.table("voice_evaluation_metrics")
            .update({"is_active": is_active, "updated_at": datetime.now(timezone.utc).isoformat()})
            .eq("id", metric_id)
            .or_(f"company_id.eq.{company_id},company_id.is.null")
            .execute()
        )
        if not resp.data:
            raise HTTPException(status_code=404, detail="Metric not found.")
        return {"ok": True, "metric": resp.data[0]}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to toggle metric: {exc}") from exc


@router.delete("/metrics/{metric_id}")
async def delete_evaluation_metric(
    metric_id: str,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Delete a metric from voice_evaluation_metrics."""
    company_id, _ = ctx
    try:
        supabase_admin.table("voice_evaluation_metrics").delete().eq("id", metric_id).or_(f"company_id.eq.{company_id},company_id.is.null").execute()
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to delete metric: {exc}") from exc


class SimulationRequest(BaseModel):
    personas: List[str] = Field(default_factory=list)
    custom_persona: Optional[str] = None
    custom_personas: List[str] = Field(default_factory=list)
    system_prompt: str
    brand_name: str = "Lucid"
    campaign_id: Optional[str] = None
    campaign_name: Optional[str] = None


class RegressionGateRequest(BaseModel):
    campaign_id: Optional[str] = None
    interaction_ids: Optional[List[str]] = None
    candidate_prompt: str
    expected_brand_name: Optional[str] = None
    limit: int = Field(default=8, ge=1, le=25)


@router.post("/simulate")
async def simulate_adversarial_calls(
    body: SimulationRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Simulate edge-case persona conversations against a prompt and evaluate them with DeepEval."""
    _company_id, _ = ctx
    if not body.system_prompt.strip():
        raise HTTPException(status_code=400, detail="system_prompt is required for simulation.")
    try:
        items = await run_adversarial_simulation(
            personas=body.personas,
            custom_persona=body.custom_persona,
            custom_personas=body.custom_personas,
            system_prompt=body.system_prompt,
            brand_name=body.brand_name or "Lucid",
            campaign_id=body.campaign_id,
            campaign_name=body.campaign_name,
            company_id=_company_id,
        )
        return {"items": items, "total": len(items)}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Simulation failed: {exc}")


@router.post("/regression")
async def run_prompt_regression_gate(
    body: RegressionGateRequest,
    ctx: Tuple[str, str] = Depends(_get_eval_admin_ctx),
) -> Dict[str, Any]:
    """Re-evaluate a golden set of past calls (prioritizing FAILs) against a candidate prompt and compare deltas."""
    company_id, _ = ctx
    if not body.candidate_prompt.strip():
        raise HTTPException(status_code=400, detail="candidate_prompt is required.")

    raw_rows = _safe_query_eval_results(
        company_id=company_id,
        campaign_id=body.campaign_id,
    )
    grouped = _group_metric_rows_to_interactions(raw_rows)
    latest_by_id: Dict[str, InteractionEvaluationResult] = {}
    for item in grouped:
        prev = latest_by_id.get(item.interaction_id)
        if not prev or item.evaluated_at > prev.evaluated_at:
            latest_by_id[item.interaction_id] = item

    if body.interaction_ids:
        target_set = set(body.interaction_ids)
        golden = [r for iid, r in latest_by_id.items() if iid in target_set]
    else:
        all_items = list(latest_by_id.values())
        # Prioritize previous FAIL / REVIEW_REQUIRED calls first for the golden regression set
        all_items.sort(
            key=lambda r: (
                0 if r.decision == "FAIL" else (1 if r.decision == "REVIEW_REQUIRED" else 2),
                r.evaluated_at,
            )
        )
        golden = all_items[: body.limit]

    if not golden:
        raise HTTPException(status_code=404, detail="No baseline evaluated calls found for regression gate.")

    adapter = TranscriptAdapter()
    evaluator = VoiceCallEvaluator()
    active_metrics = EvaluationService.load_metrics_from_db(company_id=company_id, active_only=True)
    candidate_profile = EvaluationProfile(
        name="candidate_regression",
        version="candidate",
        agent_prompt=body.candidate_prompt,
        expected_brand_name=body.expected_brand_name or "Lucid",
        campaign_id=body.campaign_id,
        metrics_config=active_metrics,
    )

    compared_items: List[Dict[str, Any]] = []
    baseline_passed = 0
    baseline_evaluable = 0
    candidate_passed = 0
    candidate_evaluable = 0
    fixed_count = 0
    regressed_count = 0
    metric_deltas_acc: Dict[str, List[float]] = defaultdict(list)

    import asyncio as _asyncio

    reg_logger = logging.getLogger(__name__)
    reg_logger.info(
        "[Regression] Starting gate: company_id=%s campaign_id=%s golden_count=%d active_metrics=%d",
        company_id,
        body.campaign_id,
        len(golden),
        len(active_metrics),
    )

    sem = _asyncio.Semaphore(4)

    async def _eval_one(idx: int, base: InteractionEvaluationResult):
        async with sem:
            reg_logger.info("[Regression] (%d/%d) Loading & evaluating %s", idx, len(golden), base.interaction_id)
            try:
                conv = await adapter.load_interaction(
                    interaction_id=base.interaction_id,
                    app_id=base.agent_id,
                    company_id=company_id,
                )
            except Exception as exc:
                reg_logger.warning("[Regression] Skipping %s (load failed: %s)", base.interaction_id, exc)
                return None
            cand = await evaluator.evaluate_conversation(conv, profile=candidate_profile)
            reg_logger.info(
                "[Regression] (%d/%d) Done %s: %s -> %s",
                idx,
                len(golden),
                base.interaction_id,
                base.decision,
                cand.decision,
            )
            return base, cand

    eval_pairs = await _asyncio.gather(*[_eval_one(i + 1, b) for i, b in enumerate(golden)])

    for pair in eval_pairs:
        if pair is None:
            continue
        base, cand = pair
        base_score = _compute_overall_score(base)
        cand_score = _compute_overall_score(cand)

        if base.decision in ("PASS", "FAIL"):
            baseline_evaluable += 1
            if base.decision == "PASS":
                baseline_passed += 1
        if cand.decision in ("PASS", "FAIL"):
            candidate_evaluable += 1
            if cand.decision == "PASS":
                candidate_passed += 1

        if base.decision == "FAIL" and cand.decision == "PASS":
            fixed_count += 1
        elif base.decision == "PASS" and cand.decision == "FAIL":
            regressed_count += 1

        base_m_map = {m.metric_name: m.score for m in base.metric_results if m.score is not None}
        for m in cand.metric_results:
            if m.score is not None and m.metric_name in base_m_map:
                metric_deltas_acc[m.metric_name].append(m.score - base_m_map[m.metric_name])

        def _extract_reasons(ev: InteractionEvaluationResult) -> List[str]:
            reasons: List[str] = []
            for v in ev.critical_violations or []:
                if v and v not in reasons:
                    reasons.append(v)
            for f in ev.findings or []:
                if f.description and f.description not in reasons:
                    reasons.append(f.description)
            for m in ev.metric_results or []:
                if m.passed is False and m.reason:
                    label = f"{m.metric_name}: {m.reason}"
                    if label not in reasons:
                        reasons.append(label)
            for rr in ev.review_reasons or []:
                if rr and rr not in reasons:
                    reasons.append(rr)
            return reasons[:5]

        def _compact_metrics(ev: InteractionEvaluationResult) -> List[Dict[str, Any]]:
            return [
                {
                    "metric_name": m.metric_name,
                    "score": m.score,
                    "passed": m.passed,
                    "status": m.status,
                    "reason": m.reason,
                }
                for m in (ev.metric_results or [])
            ]

        compared_items.append(
            {
                "interaction_id": base.interaction_id,
                "baseline_decision": base.decision,
                "baseline_score": base_score,
                "baseline_reasons": _extract_reasons(base),
                "baseline_metrics": _compact_metrics(base),
                "candidate_decision": cand.decision,
                "candidate_score": cand_score,
                "candidate_reasons": _extract_reasons(cand),
                "candidate_metrics": _compact_metrics(cand),
                "status_change": (
                    "fixed"
                    if base.decision == "FAIL" and cand.decision == "PASS"
                    else (
                        "regressed"
                        if base.decision == "PASS" and cand.decision == "FAIL"
                        else "unchanged"
                    )
                ),
            }
        )

    baseline_pass_rate = round((baseline_passed / baseline_evaluable) * 100.0, 2) if baseline_evaluable else 0.0
    candidate_pass_rate = round((candidate_passed / candidate_evaluable) * 100.0, 2) if candidate_evaluable else 0.0
    metric_deltas = {
        m_name: round((sum(vals) / len(vals)) * 100.0, 2)
        for m_name, vals in metric_deltas_acc.items()
        if vals
    }

    return {
        "total_tested": len(compared_items),
        "baseline_pass_rate": baseline_pass_rate,
        "candidate_pass_rate": candidate_pass_rate,
        "fixed_count": fixed_count,
        "regressed_count": regressed_count,
        "gate_passed": candidate_evaluable > 0 and regressed_count == 0 and candidate_pass_rate >= baseline_pass_rate,
        "metric_deltas": metric_deltas,
        "items": compared_items,
    }
