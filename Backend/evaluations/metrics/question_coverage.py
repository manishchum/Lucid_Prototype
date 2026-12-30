from __future__ import annotations

import json
from typing import List

from deepeval.metrics import ConversationalGEval
from deepeval.test_case import ConversationalTestCase, MultiTurnParams

from evaluations.findings import is_early_disconnect, match_evidence_turns
from evaluations.models import EvaluationProfile, FailureFinding, MetricResult, NormalizedConversation

METRIC_NAME = "question_coverage"


def _derive_required_questions(conv: NormalizedConversation, profile: EvaluationProfile) -> List[str]:
    """Use profile.required_questions, or derive from interaction requirements_json if configured."""
    if profile.required_questions:
        return list(profile.required_questions)

    req_raw = conv.extracted_variables.get("requirements_json")
    if isinstance(req_raw, str) and req_raw.strip():
        try:
            parsed = json.loads(req_raw)
            if isinstance(parsed, list):
                questions = [
                    str(item.get("question") or item.get("requirement") or "").strip()
                    for item in parsed
                    if isinstance(item, dict)
                    and str(item.get("priority") or "MANDATORY").upper() == "MANDATORY"
                    and (item.get("question") or item.get("requirement"))
                ]
                if questions:
                    return questions
        except (json.JSONDecodeError, TypeError):
            pass
    return []


async def evaluate_question_coverage(
    *,
    test_case: ConversationalTestCase,
    conv: NormalizedConversation,
    profile: EvaluationProfile,
    model,
) -> MetricResult:
    """Evaluate mandatory question coverage, without penalizing for questions unreachable due to early disconnect."""
    threshold = profile.thresholds.get(METRIC_NAME, 0.7)
    if len(conv.turns) < 2:
        return MetricResult(
            metric_name=METRIC_NAME,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.9,
            reason="Inconclusive: conversation has fewer than 2 turns to evaluate question coverage.",
        )

    early = is_early_disconnect(conv)
    required_questions = _derive_required_questions(conv, profile)
    early_note = (
        "\nIMPORTANT: The call ended early (candidate disconnected or short call). "
        "Do NOT penalize the assistant for questions it could not reasonably reach before the call ended. "
        "Only evaluate whether the assistant was asking relevant, structured questions up to disconnection."
        if early or conv.ended_by == "USER_ENDS"
        else ""
    )

    if not required_questions:
        criteria = (
            "No explicit mandatory question list was configured for this campaign/profile. "
            "Evaluate whether the assistant asked clear, relevant, goal-oriented questions aligned with its "
            "stated purpose in the conversation."
            f"{early_note}"
        )
    else:
        q_list = "\n".join(f"- {q}" for q in required_questions)
        criteria = (
            "Evaluate whether the voice assistant covered the mandatory questions/topics listed below "
            "(paraphrasing or asking in Hindi/Hinglish/English is valid as long as the topic was clearly asked). "
            "Distinguish between: (a) mandatory questions skipped by the agent, (b) questions asked but not answered, "
            "and (c) questions unreachable due to early user disconnection."
            f"{early_note}\nMandatory questions/topics:\n{q_list}"
        )

    metric = ConversationalGEval(
        name="Mandatory Question Coverage",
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
    confidence = 0.7 if early and not passed else 0.9

    findings = []
    if not passed:
        findings.append(
            FailureFinding(
                finding_id=f"{conv.interaction_id}:question_coverage",
                failure_category="question_coverage",
                failure_subcategory="missing_or_incomplete_questions",
                severity="high" if not early else "low",
                confidence=confidence,
                metric_name=METRIC_NAME,
                description=reason[:300],
                transcript_evidence=evidence,
                expected_behavior="Assistant should cover all configured mandatory questions in sequence.",
                actual_behavior=reason[:300],
                root_cause="Required questions were skipped or stalled during the conversation." if not early else "Call ended before later questions could be asked.",
                recommended_action="Verify question checklist ordering in the agent prompt and ensure progression after each answer." if not early else "No agent change needed if candidate disconnected early.",
                attribution="candidate" if early else "prompt",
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
