from __future__ import annotations

from deepeval.metrics import ConversationalGEval
from deepeval.test_case import ConversationalTestCase, MultiTurnParams

from evaluations.findings import is_early_disconnect, match_evidence_turns
from evaluations.models import EvaluationProfile, FailureFinding, MetricResult, NormalizedConversation

METRIC_NAME = "response_handling"


async def evaluate_response_handling(
    *,
    test_case: ConversationalTestCase,
    conv: NormalizedConversation,
    profile: EvaluationProfile,
    model,
) -> MetricResult:
    """Evaluate how the agent handled unclear/irrelevant answers, confusion, refusals, or interruptions."""
    threshold = profile.thresholds.get(METRIC_NAME, 0.7)
    if len(conv.turns) < 2:
        return MetricResult(
            metric_name=METRIC_NAME,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.9,
            reason="Inconclusive: conversation has fewer than 2 turns to evaluate response handling.",
        )

    early = is_early_disconnect(conv)
    criteria = (
        "Evaluate how effectively and empathetically the voice assistant handled user responses throughout the call:\n"
        "1. Did the assistant acknowledge and interpret user responses accurately without ignoring them?\n"
        "2. When the user gave unclear, short, or irrelevant answers, did the assistant clarify without unnecessarily repeating the full pitch?\n"
        "3. When the user asked out-of-scope questions (e.g., salary, location specifics, policy details), did the assistant redirect appropriately?\n"
        "4. When the user expressed confusion, asked to repeat, forgot the role/context, or declined to answer, did the assistant respond patiently?\n"
        "5. If transcript shows interruptions or ASR fragments, did the assistant recover gracefully?\n"
        "If none of those edge cases occurred, evaluate whether the assistant's acknowledgments and follow-ups were accurate."
    )

    metric = ConversationalGEval(
        name="Response Handling",
        evaluation_params=[MultiTurnParams.ROLE, MultiTurnParams.CONTENT],
        criteria=criteria,
        model=model,
        threshold=threshold,
        async_mode=True,
    )
    await metric.a_measure(test_case)
    passed = bool(metric.success)
    reason = str(metric.reason or "")
    evidence = match_evidence_turns(conv, reason) if not passed else []
    confidence = 0.75 if early and not passed else 0.9

    findings = []
    if not passed:
        findings.append(
            FailureFinding(
                finding_id=f"{conv.interaction_id}:response_handling",
                failure_category="response_handling",
                failure_subcategory="poor_response_adaptation",
                severity="high" if (metric.score or 0.0) < 0.5 else "medium",
                confidence=confidence,
                metric_name=METRIC_NAME,
                description=reason[:300],
                transcript_evidence=evidence,
                expected_behavior="Assistant should adapt to user responses, handle uncertainty/refusals politely, and redirect out-of-scope questions.",
                actual_behavior=reason[:300],
                root_cause="Assistant failed to adapt to user input or repeated scripted lines without addressing what the user said.",
                recommended_action="Add explicit fallback and clarification rules for short, uncertain, or off-topic user turns.",
                attribution="agent",
            )
        )

    return MetricResult(
        metric_name=METRIC_NAME,
        score=metric.score,
        threshold=threshold,
        passed=passed,
        status="PASS" if passed else "FAIL",
        inconclusive=False,
        confidence=confidence,
        reason=reason,
        evidence=evidence,
        findings=findings,
    )
