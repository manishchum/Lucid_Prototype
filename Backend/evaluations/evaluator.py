from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Callable, Coroutine, List, Optional

from deepeval.test_case import ConversationalTestCase, Turn

from evaluations.config import EvaluationConfig, create_eval_judge_model
from evaluations.deterministic import run_deterministic_validations
from evaluations.findings import extract_deterministic_findings, is_early_disconnect
from evaluations.metrics import (
    evaluate_background_noise,
    evaluate_dynamic_metric,
)
from evaluations.models import (
    EvaluationDecision,
    EvaluationProfile,
    FailureFinding,
    InteractionEvaluationResult,
    MetricResult,
    MetricRuleConfig,
    NormalizedConversation,
)

logger = logging.getLogger(__name__)


def _is_retryable_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return any(
        token in msg
        for token in (
            "429",
            "rate limit",
            "quota",
            "resource_exhausted",
            "timeout",
            "timed out",
            "503",
            "502",
            "500",
            "unavailable",
            "connection",
        )
    )


def _extract_skipped_questions(conv: NormalizedConversation) -> List[str]:
    """Extract skipped mandatory questions from requirements_json if present."""
    req_raw = conv.extracted_variables.get("requirements_json")
    if not isinstance(req_raw, str) or not req_raw.strip():
        return []
    try:
        parsed = json.loads(req_raw)
        if not isinstance(parsed, list):
            return []
        skipped: List[str] = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            ask_status = str(item.get("ask_status") or "").upper()
            priority = str(item.get("priority") or "MANDATORY").upper()
            if priority == "MANDATORY" and ask_status in ("NOT_ASKED", "SKIPPED", "UNASKED"):
                label = str(item.get("requirement") or item.get("question") or "").strip()
                if label:
                    skipped.append(label)
        return skipped
    except (json.JSONDecodeError, TypeError):
        return []


class VoiceCallEvaluator:
    """Executes deterministic validations, DeepEval metrics, and evidence-based root-cause analysis."""

    def __init__(
        self,
        eval_config: Optional[EvaluationConfig] = None,
        judge_model: Any = None,
    ) -> None:
        self.config = eval_config or EvaluationConfig()
        self._judge_model = judge_model
        self._model_cache: dict[tuple[str, str], Any] = {}

    def _get_model(
        self,
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ):
        if self._judge_model is not None and not provider and not model:
            return self._judge_model
        key = self.config.resolve_provider_and_model(provider, model)
        if key not in self._model_cache:
            self._model_cache[key] = create_eval_judge_model(
                self.config,
                provider=key[0],
                model=key[1],
            )
        return self._model_cache[key]

    async def _run_metric_with_retry(
        self,
        metric_name: str,
        coro_factory: Callable[[], Coroutine[Any, Any, MetricResult]],
        threshold: float,
    ) -> MetricResult:
        last_exc: Optional[Exception] = None
        for attempt in range(self.config.max_retries + 1):
            try:
                return await asyncio.wait_for(
                    coro_factory(),
                    timeout=self.config.timeout_seconds,
                )
            except asyncio.TimeoutError as exc:
                last_exc = exc
                logger.warning("Metric %s timed out (attempt %d)", metric_name, attempt + 1)
            except Exception as exc:
                last_exc = exc
                if not _is_retryable_error(exc) or attempt >= self.config.max_retries:
                    logger.warning("Metric %s failed: %s", metric_name, exc)
                    break
                logger.warning(
                    "Metric %s transient error (attempt %d/%d): %s",
                    metric_name,
                    attempt + 1,
                    self.config.max_retries + 1,
                    exc,
                )
            if attempt < self.config.max_retries:
                await asyncio.sleep(1.5 * (2**attempt))

        return MetricResult(
            metric_name=metric_name,
            threshold=threshold,
            passed=None,
            status="ERROR",
            inconclusive=True,
            confidence=0.0,
            reason=f"Evaluation error after retries: {type(last_exc).__name__}",
            error=str(last_exc)[:300] if last_exc else "Unknown error",
        )

    async def evaluate_conversation(
        self,
        conv: NormalizedConversation,
        profile: Optional[EvaluationProfile] = None,
    ) -> InteractionEvaluationResult:
        """Run deterministic validations + 5 calibrated DeepEval metrics + 4-state decision model."""
        prof = profile or EvaluationProfile(
            name=self.config.profile_name,
            version=self.config.profile_version,
            agent_id=conv.agent_id,
            campaign_id=conv.campaign_id,
        )

        early = is_early_disconnect(conv)

        # 1. Deterministic validations & deterministic findings
        det_checks = run_deterministic_validations(conv, prof)
        critical_det_failures = [c for c in det_checks if not c.passed and c.severity == "critical"]
        deterministic_passed = len(critical_det_failures) == 0
        det_findings = extract_deterministic_findings(conv, det_checks, prof)

        # 2. Build DeepEval ConversationalTestCase from sanitized turns
        turns = [Turn(role=t.role, content=t.content) for t in conv.turns]
        test_case = (
            ConversationalTestCase(turns=turns)
            if turns
            else ConversationalTestCase(turns=[Turn(role="user", content="")])
        )

        resolved_prov, resolved_mod = self.config.resolve_provider_and_model(
            prof.judge_provider,
            prof.judge_model,
        )
        default_judge_label = f"{resolved_prov}:{resolved_mod}"
        default_model = self._get_model(prof.judge_provider, prof.judge_model)

        configured_rules: List[MetricRuleConfig] = sorted(
            list(prof.metrics_config or []),
            key=lambda r: r.sort_order,
        )
        active_rules = [r for r in configured_rules if r.is_active]
        for r in active_rules:
            prof.thresholds[r.metric_name] = r.threshold

        if not active_rules:
            return InteractionEvaluationResult(
                interaction_id=conv.interaction_id,
                execution_id=conv.execution_id,
                company_id=conv.company_id,
                agent_id=conv.agent_id,
                agent_name=conv.agent_name,
                campaign_id=conv.campaign_id,
                campaign_name=conv.campaign_name,
                profile_name=prof.name,
                profile_version=prof.version,
                evaluator_version=self.config.evaluator_version,
                judge_model=default_judge_label,
                status="failed",
                decision="REVIEW_REQUIRED",
                overall_passed=None,
                confidence=0.0,
                early_disconnect=early,
                deterministic_passed=deterministic_passed,
                deterministic_checks=det_checks,
                metric_results=[],
                findings=det_findings,
                review_reasons=["No active evaluation metrics configured in voice_evaluation_metrics."],
                critical_violations=[c.message for c in critical_det_failures],
                error_message="No active evaluation metrics configured in voice_evaluation_metrics.",
            )

        non_blocking_metrics = {r.metric_name for r in active_rules if not r.blocking}

        metric_results: List[MetricResult] = []
        for rule in active_rules:
            m_name = rule.metric_name
            rule_prov = rule.judge_provider or prof.judge_provider
            rule_mod = rule.judge_model or prof.judge_model
            if rule.evaluator_type == "audio":
                coro_factory = lambda r=rule, rp=rule_prov, rm=rule_mod: evaluate_background_noise(
                    test_case=test_case,
                    conv=conv,
                    profile=prof,
                    model=default_model,
                    prompt_override=r.prompt or None,
                    threshold_override=r.threshold,
                    metric_name_override=r.metric_name,
                    provider_override=rp,
                    model_override=rm,
                )
            else:
                metric_model = (
                    self._get_model(rule_prov, rule_mod)
                    if (rule.judge_provider or rule.judge_model)
                    else default_model
                )
                coro_factory = lambda r=rule, mm=metric_model: evaluate_dynamic_metric(
                    test_case=test_case,
                    conv=conv,
                    profile=prof,
                    metric_cfg=r,
                    model=mm,
                )

            res = await self._run_metric_with_retry(
                m_name,
                coro_factory,
                threshold=rule.threshold,
            )
            metric_results.append(res)

        # 3. Merge findings (deduplicated by finding_id)
        all_findings: List[FailureFinding] = []
        seen_ids = set()
        for f in [*det_findings, *[f for m in metric_results for f in m.findings]]:
            key = f.finding_id or f"{f.metric_name}:{f.failure_subcategory}"
            if key not in seen_ids:
                seen_ids.add(key)
                all_findings.append(f)

        critical_violations: List[str] = [c.message for c in critical_det_failures]
        for f in all_findings:
            if f.severity == "critical" and f.description not in critical_violations:
                critical_violations.append(f.description)

        # 4. 4-state decision model: PASS | FAIL | INCONCLUSIVE | REVIEW_REQUIRED
        all_errors = all(m.error is not None for m in metric_results)
        evaluated_metrics = [m for m in metric_results if not m.inconclusive and m.passed is not None]
        all_inconclusive = len(evaluated_metrics) == 0 and not all_errors

        overall_confidence = (
            round(sum(m.confidence for m in evaluated_metrics) / len(evaluated_metrics), 3)
            if evaluated_metrics
            else 0.0
        )

        failed_metrics = [
            m for m in evaluated_metrics if m.passed is False and m.metric_name not in non_blocking_metrics
        ]
        low_conf_failures = [m for m in failed_metrics if m.confidence < self.config.low_confidence_threshold]
        has_critical_finding = any(f.severity == "critical" for f in all_findings)
        short_call = conv.duration_seconds is not None and conv.duration_seconds < 10.0
        review_reasons: List[str] = []

        if all_errors:
            status = "failed"
            decision: EvaluationDecision = "REVIEW_REQUIRED"
            overall_passed: Optional[bool] = None
            review_reasons.append("All LLM evaluation metrics failed with errors.")
        elif not deterministic_passed or has_critical_finding:
            status = "completed"
            decision = "FAIL"
            overall_passed = False
        elif short_call or all_inconclusive:
            status = "inconclusive"
            decision = "INCONCLUSIVE"
            overall_passed = None
            if short_call:
                review_reasons.append(
                    f"Call duration ({conv.duration_seconds:.1f}s) is under 10s; marked inconclusive due to insufficient signal."
                )
        elif failed_metrics:
            if low_conf_failures or (early and all(m.metric_name in ("conversation_flow", "question_coverage") for m in failed_metrics)):
                status = "completed"
                decision = "REVIEW_REQUIRED"
                overall_passed = None
                if low_conf_failures:
                    review_reasons.append("One or more failed metrics have low confidence.")
                if early:
                    review_reasons.append("Failure occurred on an early-disconnect call; confirm whether agent or candidate caused it.")
            else:
                status = "completed"
                decision = "FAIL"
                overall_passed = False
        elif overall_confidence < self.config.low_confidence_threshold:
            status = "completed"
            decision = "REVIEW_REQUIRED"
            overall_passed = None
            review_reasons.append(f"Overall evaluation confidence ({overall_confidence}) is below threshold.")
        else:
            status = "completed"
            decision = "PASS"
            overall_passed = True

        return InteractionEvaluationResult(
            interaction_id=conv.interaction_id,
            execution_id=conv.execution_id,
            company_id=conv.company_id,
            agent_id=conv.agent_id,
            agent_name=conv.agent_name,
            campaign_id=conv.campaign_id,
            campaign_name=conv.campaign_name,
            profile_name=prof.name,
            profile_version=prof.version,
            evaluator_version=self.config.evaluator_version,
            judge_model=default_judge_label,
            status=status,
            decision=decision,
            overall_passed=overall_passed,
            confidence=overall_confidence,
            early_disconnect=early,
            deterministic_passed=deterministic_passed,
            deterministic_checks=det_checks,
            metric_results=metric_results,
            findings=all_findings,
            review_reasons=review_reasons,
            critical_violations=critical_violations,
            skipped_questions=_extract_skipped_questions(conv),
            error_message="; ".join(m.error for m in metric_results if m.error) or None,
        )
