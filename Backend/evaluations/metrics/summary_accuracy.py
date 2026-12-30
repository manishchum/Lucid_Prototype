from __future__ import annotations

import json

from deepeval.metrics import GEval
from deepeval.test_case import ConversationalTestCase, LLMTestCase, SingleTurnParams

from evaluations.findings import is_early_disconnect, match_evidence_turns
from evaluations.models import EvaluationProfile, FailureFinding, MetricResult, NormalizedConversation

METRIC_NAME = "summary_accuracy"

_PLACEHOLDER_SUMMARIES = frozenset({"none", "null", "n/a", "na", "not stated", "not available", "unavailable", "-"})


async def evaluate_summary_accuracy(
    *,
    test_case: ConversationalTestCase,
    conv: NormalizedConversation,
    profile: EvaluationProfile,
    model,
) -> MetricResult:
    """Compare generated call summary and extracted variables against the actual transcript.

    Uses DeepEval GEval(INPUT=transcript, ACTUAL_OUTPUT=summary+variables) so both the
    sanitized transcript and the generated summary are explicitly present in the scoring prompt.
    """
    threshold = profile.thresholds.get(METRIC_NAME, 0.7)
    if len(conv.turns) < 2:
        return MetricResult(
            metric_name=METRIC_NAME,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.95,
            reason="Inconclusive: insufficient conversation turns (< 2) to evaluate summary accuracy.",
        )

    early = is_early_disconnect(conv)
    raw_summary = (conv.call_summary or "").strip()
    has_summary = bool(raw_summary and raw_summary.lower() not in _PLACEHOLDER_SUMMARIES)

    if not has_summary:
        if early:
            return MetricResult(
                metric_name=METRIC_NAME,
                threshold=threshold,
                status="INCONCLUSIVE",
                inconclusive=True,
                confidence=0.95,
                reason="Inconclusive: call summary unavailable because the call disconnected early.",
            )
        return MetricResult(
            metric_name=METRIC_NAME,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.85,
            reason="Inconclusive: no call_summary was generated for this interaction; cannot verify summary accuracy against transcript.",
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

    ltc = LLMTestCase(
        input=formatted_transcript,
        actual_output=actual_output,
    )

    metric = GEval(
        name="Summary Accuracy",
        evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
        criteria=(
            "Compare the generated call summary and extracted variables (actual_output) against the actual "
            "voice conversation transcript (input):\n"
            "1. Are the user's answers represented accurately without distortion?\n"
            "2. Are important details from the conversation missing from the summary?\n"
            "3. Did the summary or variables invent/hallucinate facts not supported by the transcript?\n"
            "4. Are extracted variables and final recommendation/status consistent with the transcript?\n"
            "5. If ASR/transcription quality makes a specific detail ambiguous, note that uncertainty rather than assuming."
        ),
        model=model,
        threshold=threshold,
        async_mode=True,
    )
    await metric.a_measure(ltc)
    passed = bool(metric.success)
    reason = str(metric.reason or "")
    evidence = match_evidence_turns(conv, reason) if not passed else []
    confidence = 0.85

    findings = []
    if not passed:
        findings.append(
            FailureFinding(
                finding_id=f"{conv.interaction_id}:summary_accuracy",
                failure_category="summary_accuracy",
                failure_subcategory="summary_mismatch_or_hallucination",
                severity="high" if (metric.score or 0.0) < 0.5 else "medium",
                confidence=confidence,
                metric_name=METRIC_NAME,
                description=reason[:300],
                transcript_evidence=evidence,
                expected_behavior="Call summary and extracted variables must accurately reflect candidate responses without fabrication or omission.",
                actual_behavior=reason[:300],
                root_cause="Post-call summarization or variable extraction disagreed with the transcript.",
                recommended_action="Review post-call summarization prompt and variable extraction mapping.",
                attribution="data",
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
