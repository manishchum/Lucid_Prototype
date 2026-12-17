from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional, Tuple

from fastapi import HTTPException

from utils.supabase_client import supabase_admin
from .sanitizer import mask_phone_number, sanitize_webhook_payload

logger = logging.getLogger(__name__)


def _parse_iso_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _extract_numeric_score(row: Dict[str, Any]) -> Optional[float]:
    for container_key in ("output_agent_variables", "final_agent_variables"):
        container = row.get(container_key)
        if not isinstance(container, dict):
            continue
        for k in ("score", "overall_score", "performance_score", "rating", "csat", "nps"):
            val = container.get(k)
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                return float(val)
    return None


def _extract_summary_fields(row: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[Dict[str, Any]]]:
    """Extract real summary, outcome, and evaluation dict if present in agent variables."""
    summary: Optional[str] = None
    outcome: Optional[str] = None
    evaluation: Optional[Dict[str, Any]] = None

    for container_key in ("output_agent_variables", "final_agent_variables"):
        container = row.get(container_key)
        if not isinstance(container, dict):
            continue
        if not summary:
            for k in ("summary", "call_summary", "interaction_summary", "notes"):
                v = container.get(k)
                if isinstance(v, str) and v.strip():
                    summary = v.strip()
                    break
        if not outcome:
            for k in ("outcome", "call_outcome", "disposition", "result"):
                v = container.get(k)
                if isinstance(v, str) and v.strip():
                    outcome = v.strip()
                    break
        if evaluation is None:
            score = _extract_numeric_score(row)
            strengths = container.get("strengths")
            weaknesses = container.get("weaknesses")
            feedback = container.get("feedback")
            if score is not None or strengths or weaknesses or feedback:
                evaluation = {
                    "score": score,
                    "strengths": strengths if isinstance(strengths, list) else None,
                    "weaknesses": weaknesses if isinstance(weaknesses, list) else None,
                    "feedback": str(feedback).strip() if isinstance(feedback, str) and feedback.strip() else None,
                }

    if not outcome:
        outcome = row.get("connectivity_status") or row.get("completion_status")
    return summary, outcome, evaluation


def _extract_gemini_report(row: Dict[str, Any], summary: Optional[str], outcome: Optional[str]) -> Dict[str, Any]:
    """Extract persisted Gemini report sections from output/final agent variables without calling Gemini."""
    merged: Dict[str, Any] = {}
    for container_key in ("final_agent_variables", "output_agent_variables", "gemini_report"):
        container = row.get(container_key)
        if isinstance(container, dict):
            nested = container.get("gemini_report") or container.get("report")
            if isinstance(nested, dict):
                merged.update(nested)
            merged.update(container)

    def _pick(*keys: str) -> Any:
        for k in keys:
            val = merged.get(k)
            if val is not None and val != "" and val != []:
                return val
        return None

    return {
        "executive_summary": _pick("executive_summary", "summary", "call_summary", "interaction_summary") or summary,
        "user_intent": _pick("user_intent", "intent", "caller_intent"),
        "conversation_highlights": _pick("conversation_highlights", "highlights", "key_discussion_points"),
        "key_findings": _pick("key_findings", "findings", "observations"),
        "sentiment_analysis": _pick("sentiment_analysis", "sentiment", "user_sentiment"),
        "call_outcome": _pick("call_outcome", "outcome", "disposition") or outcome,
        "follow_up_recommendations": _pick("follow_up_recommendations", "recommendations", "next_steps"),
        "overall_assessment": _pick("overall_assessment", "assessment", "feedback"),
    }


def _normalize_transcript_turns(raw_transcript: Any) -> List[Dict[str, str]]:
    turns: List[Dict[str, str]] = []
    if isinstance(raw_transcript, list):
        for item in raw_transcript:
            if isinstance(item, dict):
                speaker = str(item.get("speaker") or item.get("role") or "speaker").strip()
                text = str(item.get("text") or item.get("content") or item.get("message") or "").strip()
                if text:
                    turns.append({"speaker": speaker, "text": text})
            elif isinstance(item, str) and item.strip():
                turns.append({"speaker": "transcript", "text": item.strip()})
    elif isinstance(raw_transcript, str) and raw_transcript.strip():
        for line in raw_transcript.splitlines():
            clean = line.strip()
            if clean:
                turns.append({"speaker": "transcript", "text": clean})
    return turns


class VoiceReportsService:
    """Tenant-isolated reporting and analytics service for Voice Agent interactions."""

    def _load_metadata_maps(
        self, company_id: Optional[str]
    ) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
        camp_by_id: Dict[str, Dict[str, Any]] = {}
        camp_by_sarvam: Dict[str, Dict[str, Any]] = {}
        agent_by_id: Dict[str, Dict[str, Any]] = {}
        dep_by_sarvam: Dict[str, Dict[str, Any]] = {}

        try:
            q = supabase_admin.table("outbound_campaigns").select(
                "id, company_id, sarvam_campaign_id, campaign_name, outbound_agent_id, sarvam_agent_id"
            )
            for c in (q.execute().data or []):
                camp_by_id[str(c["id"])] = c
                if c.get("sarvam_campaign_id"):
                    camp_by_sarvam[str(c["sarvam_campaign_id"])] = c
        except Exception:
            pass

        try:
            for a in (
                supabase_admin.table("outbound_agents")
                .select("id, external_agent_id, external_agent_name")
                .execute()
                .data
                or []
            ):
                agent_by_id[str(a["id"])] = a
                if a.get("external_agent_id"):
                    agent_by_id[str(a["external_agent_id"])] = a
        except Exception:
            pass

        try:
            q_dep = supabase_admin.table("voice_agent_deployments").select(
                "id, company_id, sarvam_deployment_id, agent_id"
            )
            if company_id:
                q_dep = q_dep.eq("company_id", company_id)
            for d in (q_dep.execute().data or []):
                if d.get("sarvam_deployment_id"):
                    dep_by_sarvam[str(d["sarvam_deployment_id"])] = d
        except Exception:
            pass

        return camp_by_id, {**camp_by_sarvam, "_by_id": camp_by_id}, {**agent_by_id, "_deps": dep_by_sarvam}

    def _fetch_normalized_records(
        self,
        *,
        company_id: str,
        user_id: str,
        is_admin_tier: bool,
        is_super_admin: bool,
        filter_company_id: Optional[str] = None,
        start_dt: Optional[datetime] = None,
        end_dt: Optional[datetime] = None,
    ) -> List[Dict[str, Any]]:
        target_company = filter_company_id if (is_super_admin and filter_company_id and filter_company_id != "all") else company_id
        camp_by_id, camp_map, agent_and_dep_map = self._load_metadata_maps(target_company)
        dep_by_sarvam = agent_and_dep_map.get("_deps") or {}

        records: List[Dict[str, Any]] = []

        # 1. Outbound / Survey executions from voiceagent_call_executions
        try:
            q = (
                supabase_admin.table("voiceagent_call_executions")
                .select("*")
                .eq("is_latest_attempt", True)
                .order("created_at", desc=True)
                .limit(1000)
            )
            if target_company:
                q = q.eq("company_id", target_company)
            if not is_admin_tier and not is_super_admin:
                q = q.or_(f"employee_user_id.eq.{user_id},initiated_by_user_id.eq.{user_id}")
            if start_dt:
                q = q.gte("created_at", start_dt.isoformat())
            if end_dt:
                q = q.lte("created_at", end_dt.isoformat())

            for r in (q.execute().data or []):
                camp = camp_by_id.get(str(r.get("outbound_campaign_id") or "")) or camp_map.get(
                    str(r.get("sarvam_campaign_id") or "")
                ) or {}
                agent_id = str(camp.get("outbound_agent_id") or camp.get("sarvam_agent_id") or "unknown")
                agent_obj = agent_and_dep_map.get(agent_id) or agent_and_dep_map.get(
                    str(camp.get("sarvam_agent_id") or "")
                ) or {}
                agent_name = str(agent_obj.get("external_agent_name") or camp.get("campaign_name") or "Voice Agent")
                summary, outcome, evaluation = _extract_summary_fields(r)
                score = evaluation.get("score") if evaluation else None
                comp_status = str(r.get("completion_status") or "queued").lower()
                conn_status = str(r.get("connectivity_status") or "").lower() or None

                masked_phone = mask_phone_number(str(r.get("recipient_phone") or ""))
                user_name = r.get("recipient_name") if (is_admin_tier or is_super_admin) else None
                has_report = bool(summary or r.get("interaction_transcript"))

                records.append(
                    {
                        "id": str(r["id"]),
                        "source": "execution",
                        "interaction_id": r.get("interaction_id") or r.get("attempt_id") or str(r["id"]),
                        "attempt_id": r.get("attempt_id"),
                        "agent_id": agent_id,
                        "agent_name": agent_name,
                        "direction": "outbound",
                        "campaign_id": r.get("sarvam_campaign_id") or r.get("outbound_campaign_id"),
                        "campaign_name": camp.get("campaign_name") or r.get("sarvam_campaign_id"),
                        "deployment_id": None,
                        "user_name": user_name,
                        "masked_phone": masked_phone,
                        "contact_label": user_name or masked_phone,
                        "created_at": r.get("executed_at") or r.get("created_at"),
                        "duration_seconds": float(r["duration_seconds"]) if r.get("duration_seconds") is not None else None,
                        "status": comp_status,
                        "connectivity_status": conn_status,
                        "outcome": outcome,
                        "failure_reason": r.get("failure_reason"),
                        "evaluation_score": score,
                        "has_summary": has_report,
                        "gemini_report_status": "Generated" if has_report else "Not Generated",
                        "has_recording": bool(r.get("recording_storage_path") or r.get("recording_url")),
                        "raw": r,
                    }
                )
        except Exception as exc:
            logger.warning("VoiceReportsService: voiceagent_call_executions query failed: %s", exc)

        # 2. Inbound deployment events from voiceagent_webhook_events (admin/super-admin)
        if is_admin_tier or is_super_admin:
            try:
                wq = (
                    supabase_admin.table("voiceagent_webhook_events")
                    .select("*")
                    .eq("event_type", "inbound_call")
                    .order("received_at", desc=True)
                    .limit(500)
                )
                if target_company:
                    wq = wq.eq("company_id", target_company)
                if start_dt:
                    wq = wq.gte("received_at", start_dt.isoformat())
                if end_dt:
                    wq = wq.lte("received_at", end_dt.isoformat())

                for ev in (wq.execute().data or []):
                    payload = ev.get("payload") if isinstance(ev.get("payload"), dict) else {}
                    dep_id = str(ev.get("deployment_id") or payload.get("deployment_id") or "").strip() or None
                    dep_obj = dep_by_sarvam.get(dep_id or "") or {}
                    agent_id = str(dep_obj.get("agent_id") or payload.get("app_id") or dep_id or "inbound-agent")
                    agent_obj = agent_and_dep_map.get(agent_id) or {}
                    agent_name = str(agent_obj.get("external_agent_name") or dep_id or "Inbound Voice Agent")
                    summary, outcome, evaluation = _extract_summary_fields(payload)
                    dur = payload.get("duration")
                    masked_in_phone = mask_phone_number(str(payload.get("user_phone_number") or ""))
                    has_in_report = bool(summary or payload.get("interaction_transcript"))
                    records.append(
                        {
                            "id": f"webhook:{ev['id']}",
                            "source": "inbound_webhook",
                            "interaction_id": ev.get("interaction_id") or str(ev["id"]),
                            "attempt_id": None,
                            "agent_id": agent_id,
                            "agent_name": agent_name,
                            "direction": "inbound",
                            "campaign_id": None,
                            "campaign_name": None,
                            "deployment_id": dep_id,
                            "user_name": None,
                            "masked_phone": masked_in_phone,
                            "contact_label": masked_in_phone,
                            "created_at": payload.get("start_datetime") or ev.get("received_at"),
                            "duration_seconds": float(dur) if isinstance(dur, (int, float)) else None,
                            "status": "completed" if ev.get("processing_status") == "processed" else str(ev.get("processing_status") or "pending"),
                            "connectivity_status": "connected" if ev.get("processing_status") == "processed" else None,
                            "outcome": outcome or "inbound_completed",
                            "failure_reason": None,
                            "evaluation_score": evaluation.get("score") if evaluation else None,
                            "has_summary": has_in_report,
                            "gemini_report_status": "Generated" if has_in_report else "Not Generated",
                            "has_recording": False,
                            "raw": {**payload, **ev},
                        }
                    )
            except Exception as exc:
                logger.warning("VoiceReportsService: inbound webhook query failed: %s", exc)

        return records

    @staticmethod
    def _apply_filters(
        records: List[Dict[str, Any]],
        *,
        agent_id: Optional[str] = None,
        direction: Optional[str] = None,
        campaign_id: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        out = records
        if agent_id and agent_id != "all":
            out = [r for r in out if r["agent_id"] == agent_id]
        if direction and direction != "all":
            out = [r for r in out if r["direction"] == direction]
        if campaign_id and campaign_id != "all":
            out = [r for r in out if str(r.get("campaign_id") or r.get("deployment_id") or "") == campaign_id]
        if status and status != "all":
            s = status.lower()
            out = [
                r
                for r in out
                if r["status"] == s or (r.get("connectivity_status") or "").lower() == s
            ]
        if search and search.strip():
            q = search.strip().lower()
            out = [
                r
                for r in out
                if q in str(r.get("interaction_id") or "").lower()
                or q in str(r.get("agent_name") or "").lower()
                or q in str(r.get("campaign_name") or "").lower()
                or q in str(r.get("outcome") or "").lower()
            ]
        return out

    @staticmethod
    def _compute_kpis(records: List[Dict[str, Any]]) -> Dict[str, Any]:
        total = len(records)
        successful = sum(1 for r in records if r["status"] in ("completed", "partial"))
        failed = sum(1 for r in records if r["status"] == "failed")
        answered = sum(1 for r in records if r.get("connectivity_status") == "connected" or r["status"] in ("completed", "partial"))
        unanswered = sum(1 for r in records if r.get("connectivity_status") in ("no_answer", "busy"))
        durations = [r["duration_seconds"] for r in records if isinstance(r.get("duration_seconds"), (int, float))]
        avg_duration = round(sum(durations) / len(durations), 1) if durations else 0.0
        completion_rate = round((successful / total) * 100.0, 1) if total > 0 else 0.0
        scores = [r["evaluation_score"] for r in records if isinstance(r.get("evaluation_score"), (int, float))]
        avg_score = round(sum(scores) / len(scores), 1) if scores else None
        return {
            "total_calls": total,
            "successful_calls": successful,
            "failed_calls": failed,
            "answered_calls": answered,
            "unanswered_calls": unanswered,
            "avg_duration_seconds": avg_duration,
            "completion_rate": completion_rate,
            "avg_performance_score": avg_score,
        }

    def get_summary(
        self,
        *,
        company_id: str,
        user_id: str,
        is_admin_tier: bool,
        is_super_admin: bool,
        filter_company_id: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        agent_id: Optional[str] = None,
        direction: Optional[str] = None,
        campaign_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> Dict[str, Any]:
        end_dt = _parse_iso_dt(end_date) or datetime.now(timezone.utc)
        start_dt = _parse_iso_dt(start_date) or (end_dt - timedelta(days=30))
        window = end_dt - start_dt

        current_all = self._fetch_normalized_records(
            company_id=company_id,
            user_id=user_id,
            is_admin_tier=is_admin_tier,
            is_super_admin=is_super_admin,
            filter_company_id=filter_company_id,
            start_dt=start_dt,
            end_dt=end_dt,
        )
        filtered = self._apply_filters(
            current_all,
            agent_id=agent_id,
            direction=direction,
            campaign_id=campaign_id,
            status=status,
        )
        kpis = self._compute_kpis(filtered)

        # Previous-period comparison (only populated when prior-period records exist)
        prev_start = start_dt - window
        prev_end = start_dt
        prev_all = self._fetch_normalized_records(
            company_id=company_id,
            user_id=user_id,
            is_admin_tier=is_admin_tier,
            is_super_admin=is_super_admin,
            filter_company_id=filter_company_id,
            start_dt=prev_start,
            end_dt=prev_end,
        )
        prev_filtered = self._apply_filters(
            prev_all,
            agent_id=agent_id,
            direction=direction,
            campaign_id=campaign_id,
            status=status,
        )
        prev_kpis = self._compute_kpis(prev_filtered) if prev_filtered else None

        # Daily trends
        daily: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"date": "", "total": 0, "successful": 0, "failed": 0, "inbound": 0, "outbound": 0, "durations": [], "scores": []}
        )
        outcomes_counter: Dict[str, int] = defaultdict(int)
        agent_groups: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

        for r in filtered:
            dt = _parse_iso_dt(r.get("created_at"))
            day_key = dt.strftime("%Y-%m-%d") if dt else "unknown"
            bucket = daily[day_key]
            bucket["date"] = day_key
            bucket["total"] += 1
            if r["status"] in ("completed", "partial"):
                bucket["successful"] += 1
            elif r["status"] == "failed":
                bucket["failed"] += 1
            if r["direction"] == "inbound":
                bucket["inbound"] += 1
            else:
                bucket["outbound"] += 1
            if isinstance(r.get("duration_seconds"), (int, float)):
                bucket["durations"].append(r["duration_seconds"])
            if isinstance(r.get("evaluation_score"), (int, float)):
                bucket["scores"].append(r["evaluation_score"])

            outcomes_counter[str(r.get("outcome") or r["status"] or "unknown")] += 1
            agent_groups[r["agent_id"]].append(r)

        trends = []
        for day_key in sorted(daily.keys()):
            b = daily[day_key]
            durs = b["durations"]
            scrs = b["scores"]
            trends.append(
                {
                    "date": day_key,
                    "total": b["total"],
                    "successful": b["successful"],
                    "failed": b["failed"],
                    "inbound": b["inbound"],
                    "outbound": b["outbound"],
                    "avg_duration_seconds": round(sum(durs) / len(durs), 1) if durs else 0.0,
                    "avg_score": round(sum(scrs) / len(scrs), 1) if scrs else None,
                }
            )

        agent_breakdown = []
        for aid, grp in agent_groups.items():
            akpis = self._compute_kpis(grp)
            directions = {g["direction"] for g in grp}
            agent_breakdown.append(
                {
                    "agent_id": aid,
                    "agent_name": grp[0]["agent_name"],
                    "agent_type": "inbound / outbound" if len(directions) > 1 else next(iter(directions)),
                    **akpis,
                }
            )
        agent_breakdown.sort(key=lambda x: x["total_calls"], reverse=True)

        agents_opts = sorted(
            {r["agent_id"]: r["agent_name"] for r in current_all}.items(),
            key=lambda x: x[1],
        )
        camp_opts = sorted(
            {
                str(r.get("campaign_id") or r.get("deployment_id")): str(
                    r.get("campaign_name") or r.get("deployment_id")
                )
                for r in current_all
                if r.get("campaign_id") or r.get("deployment_id")
            }.items(),
            key=lambda x: x[1],
        )

        return {
            "kpis": kpis,
            "previous_kpis": prev_kpis,
            "trends": trends,
            "outcomes": [{"label": k, "count": v} for k, v in sorted(outcomes_counter.items(), key=lambda x: -x[1])],
            "agent_breakdown": agent_breakdown,
            "filter_options": {
                "agents": [{"id": aid, "name": aname} for aid, aname in agents_opts],
                "campaigns": [{"id": cid, "name": cname} for cid, cname in camp_opts],
            },
        }

    def list_interactions(
        self,
        *,
        company_id: str,
        user_id: str,
        is_admin_tier: bool,
        is_super_admin: bool,
        filter_company_id: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        agent_id: Optional[str] = None,
        direction: Optional[str] = None,
        campaign_id: Optional[str] = None,
        status: Optional[str] = None,
        search: Optional[str] = None,
        sort_by: str = "created_at",
        sort_dir: str = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        end_dt = _parse_iso_dt(end_date) or datetime.now(timezone.utc)
        start_dt = _parse_iso_dt(start_date) or (end_dt - timedelta(days=30))

        all_rows = self._fetch_normalized_records(
            company_id=company_id,
            user_id=user_id,
            is_admin_tier=is_admin_tier,
            is_super_admin=is_super_admin,
            filter_company_id=filter_company_id,
            start_dt=start_dt,
            end_dt=end_dt,
        )
        filtered = self._apply_filters(
            all_rows,
            agent_id=agent_id,
            direction=direction,
            campaign_id=campaign_id,
            status=status,
            search=search,
        )

        reverse = sort_dir.lower() != "asc"
        if sort_by == "duration_seconds":
            filtered.sort(key=lambda r: float(r.get("duration_seconds") or 0.0), reverse=reverse)
        elif sort_by == "status":
            filtered.sort(key=lambda r: str(r.get("status") or ""), reverse=reverse)
        else:
            filtered.sort(key=lambda r: str(r.get("created_at") or ""), reverse=reverse)

        total = len(filtered)
        total_pages = max(1, (total + page_size - 1) // page_size)
        safe_page = min(max(1, page), total_pages)
        offset = (safe_page - 1) * page_size
        page_items = [
            {k: v for k, v in item.items() if k != "raw"}
            for item in filtered[offset : offset + page_size]
        ]

        return {
            "items": page_items,
            "total": total,
            "page": safe_page,
            "page_size": page_size,
            "total_pages": total_pages,
        }

    def get_interaction_detail(
        self,
        *,
        record_id: str,
        company_id: str,
        user_id: str,
        is_admin_tier: bool,
        is_super_admin: bool,
    ) -> Dict[str, Any]:
        if record_id.startswith("webhook:"):
            if not (is_admin_tier or is_super_admin):
                raise HTTPException(status_code=403, detail="Forbidden")
            ev_id = record_id.split(":", 1)[1]
            ev_resp = (
                supabase_admin.table("voiceagent_webhook_events")
                .select("*")
                .eq("id", ev_id)
                .maybe_single()
                .execute()
            )
            ev = ev_resp.data if ev_resp else None
            if not ev:
                raise HTTPException(status_code=404, detail="Interaction not found")
            if not is_super_admin and str(ev.get("company_id") or "") != company_id:
                raise HTTPException(status_code=403, detail="Forbidden")
            payload = sanitize_webhook_payload(ev.get("payload") or {})
            summary, outcome, evaluation = _extract_summary_fields(payload)
            gemini_report = _extract_gemini_report(payload, summary, outcome)
            return {
                "id": record_id,
                "interaction_id": ev.get("interaction_id") or ev_id,
                "user_name": None,
                "masked_phone": mask_phone_number(str(payload.get("user_phone_number") or "")),
                "agent_name": payload.get("deployment_id") or "Inbound Voice Agent",
                "direction": "inbound",
                "created_at": payload.get("start_datetime") or ev.get("received_at"),
                "duration_seconds": payload.get("duration"),
                "status": "completed" if ev.get("processing_status") == "processed" else ev.get("processing_status"),
                "connectivity_status": "connected" if ev.get("processing_status") == "processed" else None,
                "campaign_name": None,
                "deployment_id": ev.get("deployment_id") or payload.get("deployment_id"),
                "summary": summary,
                "outcome": outcome,
                "failure_reason": None,
                "gemini_report": gemini_report,
                "transcript_turns": _normalize_transcript_turns(payload.get("interaction_transcript")),
                "recording_signed_url": None,
                "output_variables": payload.get("output_agent_variables") or payload.get("final_agent_variables") or {},
                "evaluation": evaluation,
            }

        exec_resp = (
            supabase_admin.table("voiceagent_call_executions")
            .select("*")
            .eq("id", record_id)
            .maybe_single()
            .execute()
        )
        row = exec_resp.data if exec_resp else None
        if not row:
            raise HTTPException(status_code=404, detail="Interaction not found")
        if not is_super_admin and str(row.get("company_id") or "") != company_id:
            raise HTTPException(status_code=403, detail="Forbidden")
        if not is_admin_tier and not is_super_admin:
            if str(row.get("employee_user_id") or "") != user_id and str(row.get("initiated_by_user_id") or "") != user_id:
                raise HTTPException(status_code=403, detail="Forbidden")

        sanitized_row = sanitize_webhook_payload(row)
        summary, outcome, evaluation = _extract_summary_fields(sanitized_row)
        gemini_report = _extract_gemini_report(sanitized_row, summary, outcome)
        signed_url: Optional[str] = None
        storage_path = row.get("recording_storage_path")
        if storage_path:
            try:
                signed = supabase_admin.storage.from_("voice-recordings").create_signed_url(storage_path, 3600)
                if isinstance(signed, dict):
                    signed_url = signed.get("signedURL") or signed.get("signedUrl")
            except Exception:
                signed_url = None

        return {
            "id": str(row["id"]),
            "interaction_id": row.get("interaction_id") or row.get("attempt_id") or str(row["id"]),
            "user_name": row.get("recipient_name") if (is_admin_tier or is_super_admin) else None,
            "masked_phone": mask_phone_number(str(row.get("recipient_phone") or "")),
            "agent_name": row.get("sarvam_campaign_id") or "Voice Agent",
            "direction": "outbound",
            "created_at": row.get("executed_at") or row.get("created_at"),
            "duration_seconds": row.get("duration_seconds"),
            "status": row.get("completion_status"),
            "connectivity_status": row.get("connectivity_status"),
            "campaign_name": row.get("sarvam_campaign_id"),
            "deployment_id": None,
            "summary": summary,
            "outcome": outcome,
            "failure_reason": row.get("failure_reason"),
            "gemini_report": gemini_report,
            "transcript_turns": _normalize_transcript_turns(sanitized_row.get("interaction_transcript")),
            "recording_signed_url": signed_url,
            "output_variables": sanitized_row.get("output_agent_variables") or sanitized_row.get("final_agent_variables") or {},
            "evaluation": evaluation,
        }
