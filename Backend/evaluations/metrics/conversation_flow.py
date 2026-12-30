from __future__ import annotations

from deepeval.metrics import ConversationalGEval
from deepeval.test_case import ConversationalTestCase, MultiTurnParams

from evaluations.findings import is_early_disconnect, match_evidence_turns
from evaluations.models import EvaluationProfile, FailureFinding, MetricResult, NormalizedConversation

METRIC_NAME = "conversation_flow"


async def evaluate_conversation_flow(
    *,
    test_case: ConversationalTestCase,
    conv: NormalizedConversation,
    profile: EvaluationProfile,
    model,
) -> MetricResult:
    """Evaluate greeting, logical sequence, topic transitions, short-turn recovery, and lack of repetition."""
    threshold = profile.thresholds.get(METRIC_NAME, 0.7)
    if len(conv.turns) < 2:
        return MetricResult(
            metric_name=METRIC_NAME,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.9,
            reason="Inconclusive: conversation has fewer than 2 turns to evaluate flow.",
        )

    early = is_early_disconnect(conv)
    flow_steps = "\n".join(f"- {step}" for step in profile.expected_flow_steps)
    early_note = (
        "\nIMPORTANT: This call ended early (candidate/user disconnected or short call). "
        "Do NOT penalize the assistant for an abrupt ending or unreached later steps if the assistant "
        "was following a logical flow up to the point of disconnection."
        if early or conv.ended_by == "USER_ENDS"
        else ""
    )

    criteria = (
        "Evaluate whether the voice assistant followed a natural, logical conversation flow:\n"
        "1. Did the assistant greet and introduce itself/purpose appropriately at the start?\n"
        "2. Did it avoid repeating its introductory pitch or repeating already-answered questions?\n"
        "3. Did it recover naturally from short, minimal, or unclear user responses?\n"
        "4. Did it transition smoothly between topics and ask relevant follow-up questions?\n"
        "5. Conversations may be in Hindi, Hinglish, or English; judge flow regardless of language.\n"
        f"Expected flow reference:\n{flow_steps}{early_note}"
    )

    metric = ConversationalGEval(
        name="Conversation Flow",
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
                finding_id=f"{conv.interaction_id}:conversation_flow",
                failure_category="conversation_flow",
                failure_subcategory="flow_disruption_or_repetition",
                severity="high" if (metric.score or 0.0) < 0.5 else "medium",
                confidence=confidence,
                metric_name=METRIC_NAME,
                description=reason[:300],
                transcript_evidence=evidence,
                expected_behavior="Assistant should progress smoothly through greeting, questions, and closing without unnecessary repetition.",
                actual_behavior=reason[:300],
                root_cause="Conversation flow broke down (e.g., repeated intro/questions or abrupt transitions) based on transcript turns.",
                recommended_action="Review turn transitions and add short-turn recovery instructions in the agent prompt.",
                attribution="prompt" if "repeat" in reason.lower() else "agent",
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
