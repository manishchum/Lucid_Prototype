from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Set
from uuid import uuid4

from utils.supabase_client import supabase_admin

from evaluations.config import EvaluationConfig
from evaluations.evaluator import VoiceCallEvaluator
from evaluations.models import (
    EvaluationProfile,
    EvaluationRunSummary,
    InteractionEvaluationResult,
    MetricRuleConfig,
    NormalizedConversation,
)
from evaluations.services.evaluation_result_service import EvaluationResultService
from evaluations.transcript_adapter import TranscriptAdapter

logger = logging.getLogger(__name__)


class EvaluationService:
    """Orchestrates async voice-call evaluation runs, deduplication, retries, and persistence."""

    def __init__(
        self,
        *,
        eval_config: Optional[EvaluationConfig] = None,
        adapter: Optional[TranscriptAdapter] = None,
        evaluator: Optional[VoiceCallEvaluator] = None,
    ) -> None:
        self.config = eval_config or EvaluationConfig()
        self.adapter = adapter or TranscriptAdapter()
        self.evaluator = evaluator or VoiceCallEvaluator(eval_config=self.config)

    @staticmethod
    def _db_available() -> bool:
        """Check if voice_evaluation_runs table exists in Supabase."""
        try:
            supabase_admin.table("voice_evaluation_runs").select("id").limit(1).execute()
            return True
        except Exception:
            return False

    def _get_evaluated_interaction_ids(
        self,
        *,
        profile_name: str,
        profile_version: str,
    ) -> Set[str]:
        try:
            resp = (
                supabase_admin.table("voice_evaluation_results")
                .select("interaction_id")
                .eq("profile_name", profile_name)
                .eq("profile_version", profile_version)
                .in_("status", ["completed", "inconclusive"])
                .limit(5000)
                .execute()
            )
            return {
                str(r.get("interaction_id") or "").strip()
                for r in (resp.data or [])
                if r.get("interaction_id")
            }
        except Exception:
            return set()

    def _is_already_evaluated(
        self,
        *,
        interaction_id: str,
        profile_name: str,
        profile_version: str,
    ) -> bool:
        try:
            resp = (
                supabase_admin.table("voice_evaluation_results")
                .select("id, status")
                .eq("interaction_id", interaction_id)
                .eq("profile_name", profile_name)
                .eq("profile_version", profile_version)
                .in_("status", ["completed", "inconclusive"])
                .limit(1)
                .execute()
            )
            return bool(resp.data)
        except Exception:
            return False

    def _get_evaluated_interaction_ids(
        self,
        *,
        profile_name: str,
        profile_version: str,
    ) -> Set[str]:
        try:
            resp = (
                supabase_admin.table("voice_evaluation_results")
                .select("interaction_id")
                .eq("profile_name", profile_name)
                .eq("profile_version", profile_version)
                .in_("status", ["completed", "inconclusive"])
                .limit(5000)
                .execute()
            )
            return {
                str(r.get("interaction_id") or "").strip()
                for r in (resp.data or [])
                if r.get("interaction_id")
            }
        except Exception:
            return set()

    def _create_run_record(
        self,
        *,
        run_id: str,
        company_id: Optional[str],
        profile: EvaluationProfile,
        trigger_type: str,
        total_interactions: int,
        initiated_by_user_id: Optional[str] = None,
    ) -> None:
        if not company_id:
            return
        try:
            supabase_admin.table("voice_evaluation_runs").upsert(
                {
                    "id": run_id,
                    "company_id": company_id,
                    "agent_id": profile.agent_id,
                    "campaign_id": profile.campaign_id,
                    "profile_name": profile.name,
                    "profile_version": profile.version,
                    "judge_model": f"{self.config.provider}:{self.config.model}",
                    "trigger_type": trigger_type,
                    "status": "running",
                    "total_interactions": total_interactions,
                    "initiated_by_user_id": initiated_by_user_id,
                    "started_at": datetime.now(timezone.utc).isoformat(),
                },
                on_conflict="id",
            ).execute()
        except Exception as exc:
            logger.debug("Skipping DB run upsert (table may not be migrated yet): %s", exc)

    def _update_run_record(
        self,
        *,
        run_id: str,
        status: str,
        summary: EvaluationRunSummary,
        error_message: Optional[str] = None,
    ) -> None:
        try:
            supabase_admin.table("voice_evaluation_runs").update(
                {
                    "status": status,
                    "completed_interactions": summary.completed_calls + summary.inconclusive_calls,
                    "failed_interactions": summary.failed_evaluation_calls,
                    "passed_interactions": summary.passed_calls,
                    "pass_rate": summary.pass_rate,
                    "summary_json": summary.model_dump(mode="json"),
                    "error_message": error_message,
                    "completed_at": datetime.now(timezone.utc).isoformat(),
                }
            ).eq("id", run_id).execute()
        except Exception as exc:
            logger.debug("Skipping DB run update: %s", exc)

    def _persist_result(
        self,
        *,
        run_id: str,
        result: InteractionEvaluationResult,
    ) -> None:
        if not result.company_id:
            return
        try:
            metric_rows = []
            for m in result.metric_results:
                metric_rows.append(
                    {
                        "run_id": run_id,
                        "company_id": result.company_id,
                        "interaction_id": result.interaction_id,
                        "execution_id": result.execution_id,
                        "agent_id": result.agent_id,
                        "campaign_id": result.campaign_id,
                        "profile_name": result.profile_name,
                        "profile_version": result.profile_version,
                        "evaluator_version": result.evaluator_version,
                        "judge_model": result.judge_model,
                        "metric_name": m.metric_name,
                        "score": m.score,
                        "threshold": m.threshold,
                        "passed": m.passed,
                        "inconclusive": m.inconclusive,
                        "reason": m.reason,
                        "evidence": m.evidence,
                        "status": result.status,
                        "decision": result.decision,
                        "overall_passed": result.overall_passed,
                        "confidence": result.confidence,
                        "early_disconnect": result.early_disconnect,
                        "deterministic_passed": result.deterministic_passed,
                        "deterministic_checks": [c.model_dump(mode="json") for c in result.deterministic_checks],
                        "findings": [f.model_dump(mode="json") for f in result.findings],
                        "review_reasons": result.review_reasons,
                        "critical_violations": result.critical_violations,
                        "skipped_questions": result.skipped_questions,
                        "error_message": m.error or result.error_message,
                        "evaluated_at": result.evaluated_at.isoformat(),
                    }
                )
            if metric_rows:
                # Use delete + insert instead of PostgREST upsert because
                # uq_voice_eval_results_run_interaction_metric is a partial unique index
                # (WHERE run_id IS NOT NULL), which PostgREST ON CONFLICT cannot target (42P10).
                supabase_admin.table("voice_evaluation_results").delete().eq(
                    "run_id", run_id
                ).eq("interaction_id", result.interaction_id).execute()
                supabase_admin.table("voice_evaluation_results").insert(metric_rows).execute()
        except Exception as exc:
            logger.warning("Skipping DB result upsert: %s", exc)

    @staticmethod
    def load_metrics_from_db(
        company_id: Optional[str] = None,
        *,
        active_only: bool = True,
    ) -> List[MetricRuleConfig]:
        """Load evaluation metrics from voice_evaluation_metrics (company-specific overrides global)."""
        try:
            q = supabase_admin.table("voice_evaluation_metrics").select("*")
            if company_id:
                q = q.or_(f"company_id.eq.{company_id},company_id.is.null")
            else:
                q = q.is_("company_id", "null")
            resp = q.order("sort_order", desc=False).execute()
            rows = resp.data or []
        except Exception as exc:
            logger.debug("Skipping DB metrics lookup: %s", exc)
            return []

        merged: Dict[str, MetricRuleConfig] = {}
        # Process global rows first, then company-specific rows so company overrides global
        ordered_rows = sorted(rows, key=lambda r: (0 if r.get("company_id") is None else 1, int(r.get("sort_order") or 0)))
        for row in ordered_rows:
            m_name = str(row.get("metric_name") or "").strip()
            if not m_name:
                continue
            merged[m_name] = MetricRuleConfig(
                id=str(row["id"]) if row.get("id") else None,
                metric_name=m_name,
                display_name=row.get("display_name"),
                description=row.get("description"),
                is_active=bool(row.get("is_active", True)),
                evaluator_type=row.get("evaluator_type") or "llm_transcript",
                prompt=str(row.get("prompt") or ""),
                threshold=float(row.get("threshold") if row.get("threshold") is not None else 0.7),
                blocking=bool(row.get("blocking", True)),
                severity_on_fail=row.get("severity_on_fail") or "medium",
                failure_category=str(row.get("failure_category") or "custom_rule_violation"),
                sort_order=int(row.get("sort_order") or 0),
                judge_provider=row.get("judge_provider"),
                judge_model=row.get("judge_model"),
            )

        rules = sorted(merged.values(), key=lambda r: (r.sort_order, r.metric_name))
        if active_only:
            return [r for r in rules if r.is_active]
        return rules

    def load_profile_from_db(
        self,
        *,
        company_id: Optional[str],
        profile_name: Optional[str] = None,
        profile_version: Optional[str] = None,
    ) -> Optional[EvaluationProfile]:
        """Fetch an active evaluation profile (including metrics_config) from voice_evaluation_profiles."""
        if not company_id:
            return None
        try:
            q = (
                supabase_admin.table("voice_evaluation_profiles")
                .select("*")
                .eq("company_id", company_id)
                .eq("is_active", True)
            )
            if profile_name:
                q = q.eq("name", profile_name)
            if profile_version:
                q = q.eq("version", profile_version)
            resp = q.order("updated_at", desc=True).limit(1).execute()
            row = (resp.data or [None])[0]
            if not row:
                return None
            raw_metrics = row.get("metrics_config") or []
            parsed_metrics = [MetricRuleConfig(**m) for m in raw_metrics if isinstance(m, dict)]
            return EvaluationProfile(
                name=str(row.get("name") or self.config.profile_name),
                version=str(row.get("version") or self.config.profile_version),
                agent_id=row.get("agent_id"),
                campaign_id=row.get("campaign_id"),
                agent_prompt=row.get("agent_prompt"),
                guardrails=list(row.get("guardrails") or []),
                required_questions=list(row.get("required_questions") or []),
                expected_flow_steps=list(row.get("expected_flow_steps") or []),
                language_requirements=row.get("language_requirements"),
                summary_required_fields=list(row.get("summary_required_fields") or ["call_summary"]),
                thresholds=dict(row.get("thresholds") or {}),
                judge_provider=row.get("judge_provider"),
                judge_model=row.get("judge_model"),
                metrics_config=parsed_metrics,
            )
        except Exception as exc:
            logger.debug("Skipping DB profile lookup: %s", exc)
            return None

    async def evaluate_conversations(
        self,
        conversations: List[NormalizedConversation],
        *,
        profile: Optional[EvaluationProfile] = None,
        company_id: Optional[str] = None,
        trigger_type: str = "manual_batch",
        force_rerun: bool = False,
        initiated_by_user_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Evaluate a list of NormalizedConversations concurrently with deduplication and persistence."""
        resolved_run_id = run_id or str(uuid4())
        resolved_company_id = company_id or (conversations[0].company_id if conversations else None)

        prof = profile
        if prof is None or not prof.metrics_config:
            db_prof = self.load_profile_from_db(
                company_id=resolved_company_id,
                profile_name=prof.name if prof else None,
                profile_version=prof.version if prof else None,
            )
            if db_prof is not None:
                prof = db_prof
        if prof is None:
            prof = EvaluationProfile(
                name=self.config.profile_name,
                version=self.config.profile_version,
            )
        if not prof.metrics_config:
            prof.metrics_config = self.load_metrics_from_db(
                company_id=resolved_company_id,
                active_only=True,
            )

        to_evaluate: List[NormalizedConversation] = []
        skipped_existing: List[str] = []
        for conv in conversations:
            if not force_rerun and self._is_already_evaluated(
                interaction_id=conv.interaction_id,
                profile_name=prof.name,
                profile_version=prof.version,
            ):
                skipped_existing.append(conv.interaction_id)
                continue
            to_evaluate.append(conv)

        self._create_run_record(
            run_id=resolved_run_id,
            company_id=resolved_company_id,
            profile=prof,
            trigger_type=trigger_type,
            total_interactions=len(to_evaluate),
            initiated_by_user_id=initiated_by_user_id,
        )

        sem = asyncio.Semaphore(max(1, self.config.concurrency))
        progress = {"completed": 0, "passed": 0, "failed": 0}

        async def _eval_one(conv: NormalizedConversation) -> InteractionEvaluationResult:
            async with sem:
                res = await self.evaluator.evaluate_conversation(conv, profile=prof)
                self._persist_result(run_id=resolved_run_id, result=res)
                progress["completed"] += 1
                if res.decision == "PASS":
                    progress["passed"] += 1
                elif res.decision == "FAIL":
                    progress["failed"] += 1
                try:
                    supabase_admin.table("voice_evaluation_runs").update(
                        {
                            "completed_interactions": progress["completed"],
                            "passed_interactions": progress["passed"],
                            "failed_interactions": progress["failed"],
                        }
                    ).eq("id", resolved_run_id).execute()
                except Exception:
                    pass
                return res

        results: List[InteractionEvaluationResult] = []
        if to_evaluate:
            results = list(await asyncio.gather(*[_eval_one(c) for c in to_evaluate]))

        summary = EvaluationResultService.summarize(
            results,
            run_id=resolved_run_id,
            evaluator_version=self.config.evaluator_version,
        )
        final_status = "failed" if (results and summary.failed_evaluation_calls == len(results)) else "completed"
        self._update_run_record(run_id=resolved_run_id, status=final_status, summary=summary)

        return {
            "run_id": resolved_run_id,
            "status": final_status,
            "profile_name": prof.name,
            "profile_version": prof.version,
            "judge_model": f"{self.config.provider}:{self.config.model}",
            "skipped_already_evaluated": skipped_existing,
            "summary": summary,
            "results": results,
        }

    async def evaluate_single(
        self,
        *,
        interaction_id: str,
        app_id: Optional[str] = None,
        company_id: Optional[str] = None,
        profile: Optional[EvaluationProfile] = None,
        force_rerun: bool = False,
        initiated_by_user_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        conv = await self.adapter.load_interaction(
            interaction_id=interaction_id,
            app_id=app_id,
            company_id=company_id,
        )
        return await self.evaluate_conversations(
            [conv],
            profile=profile,
            company_id=company_id or conv.company_id,
            trigger_type="single_interaction",
            force_rerun=force_rerun,
            initiated_by_user_id=initiated_by_user_id,
            run_id=run_id,
        )

    async def evaluate_batch(
        self,
        *,
        interaction_ids: List[str],
        app_id: Optional[str] = None,
        company_id: Optional[str] = None,
        profile: Optional[EvaluationProfile] = None,
        force_rerun: bool = False,
        initiated_by_user_id: Optional[str] = None,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        convs: List[NormalizedConversation] = []
        for iid in interaction_ids:
            convs.append(
                await self.adapter.load_interaction(
                    interaction_id=iid,
                    app_id=app_id,
                    company_id=company_id,
                )
            )
        return await self.evaluate_conversations(
            convs,
            profile=profile,
            company_id=company_id,
            trigger_type="manual_batch",
            force_rerun=force_rerun,
            initiated_by_user_id=initiated_by_user_id,
            run_id=run_id,
        )

    async def evaluate_agent_calls(
        self,
        *,
        app_id: str,
        limit: int = 30,
        min_messages: int = 2,
        company_id: Optional[str] = None,
        profile: Optional[EvaluationProfile] = None,
        force_rerun: bool = False,
        initiated_by_user_id: Optional[str] = None,
        run_id: Optional[str] = None,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        selection_mode: str = "unevaluated_only",
        offset: int = 0,
        sample_percent: Optional[float] = None,
    ) -> Dict[str, Any]:
        prof = profile or EvaluationProfile(
            name=self.config.profile_name,
            version=self.config.profile_version,
            agent_id=app_id,
        )
        exclude_ids: Optional[Set[str]] = None
        if not force_rerun and selection_mode in ("unevaluated_only", "random_sample", "even_spread"):
            exclude_ids = self._get_evaluated_interaction_ids(
                profile_name=prof.name,
                profile_version=prof.version,
            )
        convs = await self.adapter.load_sarvam_batch(
            app_id=app_id,
            limit=limit,
            min_messages=min_messages,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            company_id=company_id,
            selection_mode=selection_mode,
            offset=offset,
            sample_percent=sample_percent,
            exclude_interaction_ids=exclude_ids,
        )
        return await self.evaluate_conversations(
            convs,
            profile=prof,
            company_id=company_id,
            trigger_type="agent_batch",
            force_rerun=force_rerun,
            initiated_by_user_id=initiated_by_user_id,
            run_id=run_id,
        )

    async def evaluate_campaign_calls(
        self,
        *,
        app_id: str,
        campaign_id: str,
        limit: int = 30,
        min_messages: int = 2,
        company_id: Optional[str] = None,
        profile: Optional[EvaluationProfile] = None,
        force_rerun: bool = False,
        initiated_by_user_id: Optional[str] = None,
        run_id: Optional[str] = None,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        selection_mode: str = "unevaluated_only",
        offset: int = 0,
        sample_percent: Optional[float] = None,
    ) -> Dict[str, Any]:
        prof = profile or EvaluationProfile(
            name=self.config.profile_name,
            version=self.config.profile_version,
            agent_id=app_id,
            campaign_id=campaign_id,
        )
        exclude_ids: Optional[Set[str]] = None
        if not force_rerun and selection_mode in ("unevaluated_only", "random_sample", "even_spread"):
            exclude_ids = self._get_evaluated_interaction_ids(
                profile_name=prof.name,
                profile_version=prof.version,
            )
        convs = await self.adapter.load_sarvam_batch(
            app_id=app_id,
            campaign_id=campaign_id,
            limit=limit,
            min_messages=min_messages,
            start_datetime=start_datetime,
            end_datetime=end_datetime,
            company_id=company_id,
            selection_mode=selection_mode,
            offset=offset,
            sample_percent=sample_percent,
            exclude_interaction_ids=exclude_ids,
        )
        return await self.evaluate_conversations(
            convs,
            profile=prof,
            company_id=company_id,
            trigger_type="campaign_batch",
            force_rerun=force_rerun,
            initiated_by_user_id=initiated_by_user_id,
            run_id=run_id,
        )
