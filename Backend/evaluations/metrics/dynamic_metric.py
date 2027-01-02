from __future__ import annotations

import json
from typing import Any

from deepeval.metrics import ConversationalGEval, GEval
from deepeval.test_case import (
    ConversationalTestCase,
    LLMTestCase,
    MultiTurnParams,
    SingleTurnParams,
)

from evaluations.findings import is_early_disconnect, match_evidence_turns
from evaluations.models import (
    EvaluationProfile,
    FailureFinding,
    MetricResult,
    MetricRuleConfig,
    NormalizedConversation,
)

_PLACEHOLDER_SUMMARIES = frozenset(
    {"none", "null", "n/a", "na", "not stated", "not available", "unavailable", "-"}
)


async def evaluate_dynamic_metric(
    *,
    test_case: ConversationalTestCase,
    conv: NormalizedConversation,
    profile: EvaluationProfile,
    metric_cfg: MetricRuleConfig,
    model: Any,
) -> MetricResult:
    """Evaluate any DB-defined metric using its stored prompt, evaluator_type, and threshold."""
    metric_name = metric_cfg.metric_name
    display_name = metric_cfg.display_name or metric_name.replace("_", " ").title()
    threshold = metric_cfg.threshold

    if len(conv.turns) < 2:
        return MetricResult(
            metric_name=metric_name,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.9,
            reason=f"Inconclusive: conversation has fewer than 2 turns to evaluate {display_name}.",
        )

    db_prompt = (metric_cfg.prompt or "").strip()
    if not db_prompt:
        return MetricResult(
            metric_name=metric_name,
            threshold=threshold,
            status="ERROR",
            inconclusive=True,
            confidence=0.0,
            error="Metric prompt is empty in voice_evaluation_metrics.",
            reason=f"Metric '{display_name}' has no prompt configured in the database.",
        )

    criteria = db_prompt
    replacements = {
        "{{brand}}": profile.expected_brand_name or "",
        "{{agent_prompt}}": (profile.agent_prompt or "")[:2000],
        "{{guardrails}}": "\n".join(f"- {g}" for g in profile.guardrails) if profile.guardrails else "",
        "{{required_questions}}": "\n".join(f"- {q}" for q in profile.required_questions) if profile.required_questions else "",
        "{{flow_steps}}": "\n".join(f"- {s}" for s in profile.expected_flow_steps) if profile.expected_flow_steps else "",
        "{{language}}": profile.language_requirements or "",
    }
    for placeholder, val in replacements.items():
        if placeholder in criteria:
            criteria = criteria.replace(placeholder, val)

    # Append agent_prompt reference only if not already referenced via placeholder
    if (
        profile.agent_prompt
        and "{{agent_prompt}}" not in db_prompt
        and metric_cfg.evaluator_type != "summary_comparison"
    ):
        criteria = f"{criteria}\n\nAgent system prompt reference:\n{profile.agent_prompt[:2000]}"

    if (
        profile.required_questions
        and "{{required_questions}}" not in db_prompt
        and metric_cfg.evaluator_type != "summary_comparison"
    ):
        criteria = f"{criteria}\n\nRequired questions:\n" + "\n".join(f"- {q}" for q in profile.required_questions)

    if metric_cfg.evaluator_type == "summary_comparison":
        early = is_early_disconnect(conv)
        raw_summary = (conv.call_summary or "").strip()
        has_summary = bool(raw_summary and raw_summary.lower() not in _PLACEHOLDER_SUMMARIES)
        if not has_summary:
            reason = (
                "Inconclusive: call summary unavailable because the call disconnected early."
                if early
                else "Inconclusive: no call_summary was generated for this interaction; cannot verify against transcript."
            )
            return MetricResult(
                metric_name=metric_name,
                threshold=threshold,
                status="INCONCLUSIVE",
                inconclusive=True,
                confidence=0.95 if early else 0.85,
                reason=reason,
            )

        formatted_transcript = "\n".join(
            f"Turn {t.turn_id} ({t.role}): {t.content}" for t in conv.turns
        )
        compact_vars = {
            k: v
            for k, v in conv.extracted_variables.items()
            if k not in ("call_summary", "screening_summary")
        }
        actual_output = (
            f"Generated Call Summary:\n{raw_summary}\n\n"
            f"Extracted Variables:\n{json.dumps(compact_vars, ensure_ascii=False)[:2500]}"
        )
        metric = GEval(
            name=display_name,
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            criteria=criteria,
            model=model,
            threshold=threshold,
            async_mode=True,
        )
        await metric.a_measure(LLMTestCase(input=formatted_transcript, actual_output=actual_output))
    else:
        metric = ConversationalGEval(
            name=display_name,
            evaluation_params=[MultiTurnParams.ROLE, MultiTurnParams.CONTENT],
            criteria=criteria,
            model=model,
            threshold=threshold,
            async_mode=True,
        )
        await metric.a_measure(test_case)

    score = float(metric.score) if metric.score is not None else 0.0
    passed = score >= threshold
    reason = str(metric.reason or f"{display_name} evaluated.").strip()
    evidence = match_evidence_turns(conv, reason) if not passed else []

    findings = []
    if not passed:
        findings.append(
            FailureFinding(
                finding_id=f"{conv.interaction_id}:{metric_name}",
                failure_category=metric_cfg.failure_category or "custom_rule_violation",
                failure_subcategory=metric_name,
                severity=metric_cfg.severity_on_fail,
                confidence=0.85,
                metric_name=metric_name,
                description=f"{display_name} scored {round(score * 100)}% (threshold {round(threshold * 100)}%). {reason}",
                transcript_evidence=evidence,
                expected_behavior=db_prompt[:300],
                actual_behavior=reason[:300],
                root_cause=f"Conversation did not satisfy the '{display_name}' criteria.",
                recommended_action=f"Review prompt or agent behavior against '{display_name}' criteria.",
                attribution="prompt",
            )
        )

    return MetricResult(
        metric_name=metric_name,
        score=round(score, 3),
        threshold=threshold,
        passed=passed,
        status="PASS" if passed else "FAIL",
        inconclusive=False,
        confidence=0.85,
        reason=reason,
        evidence=evidence,
        findings=findings,
    )
