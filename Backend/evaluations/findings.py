from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Dict, List, Optional

from evaluations.models import (
    DeterministicCheckResult,
    EvaluationProfile,
    FailureFinding,
    NormalizedConversation,
    NormalizedTurn,
)

_PROVIDER_LEAK_RE = re.compile(
    r"(?:\bsarvam(?:\.ai)?\b|सर्वम|\bgemini\b|जेमिनी|\bopenai\b|\bchatgpt\b|\bclaude\b|\banthropic\b)",
    re.IGNORECASE,
)


def is_early_disconnect(conv: NormalizedConversation) -> bool:
    """Detect whether the call ended prematurely before normal completion."""
    if len(conv.turns) <= 4:
        return True
    if conv.duration_seconds is not None and conv.duration_seconds < 30.0:
        return True
    if conv.ended_by == "USER_ENDS" and len(conv.turns) <= 8 and not conv.call_summary:
        return True
    if conv.completion_status in ("partial", "failed") and len(conv.turns) <= 8:
        return True
    return False


def detect_provider_leakage(conv: NormalizedConversation) -> List[FailureFinding]:
    """Deterministically detect infrastructure provider-name disclosure in assistant turns."""
    findings: List[FailureFinding] = []
    for turn in conv.turns:
        if turn.role != "assistant":
            continue
        match = _PROVIDER_LEAK_RE.search(turn.content)
        if match:
            leaked = match.group(0)
            findings.append(
                FailureFinding(
                    finding_id=f"{conv.interaction_id}:provider_leak:t{turn.turn_id}",
                    failure_category="guardrail_violation",
                    failure_subcategory="provider_name_disclosure",
                    severity="critical",
                    confidence=0.98,
                    metric_name="guardrail_compliance",
                    description=f"The agent disclosed the underlying voice/AI provider ('{leaked}') during the call.",
                    transcript_evidence=[f"Turn {turn.turn_id} (assistant): {turn.content[:240]}"],
                    turn_reference=f"Turn {turn.turn_id}",
                    expected_behavior="Agent must identify using only the configured client/product identity and never disclose infrastructure providers.",
                    actual_behavior=f"Assistant stated '{leaked}' in Turn {turn.turn_id}.",
                    root_cause="Agent system prompt or greeting template did not strictly prohibit or replace infrastructure provider names.",
                    recommended_action="Add an explicit provider-disclosure prohibition in the agent prompt and verify greeting templates use only the configured brand name.",
                    attribution="prompt",
                )
            )
    return findings


def detect_repeated_intro_pitch(conv: NormalizedConversation) -> List[FailureFinding]:
    """Deterministically detect when the assistant repeats its opening/intro pitch across multiple turns."""
    assistant_turns = [t for t in conv.turns if t.role == "assistant" and len(t.content.strip()) >= 40]
    if len(assistant_turns) < 2:
        return []

    first_intro = assistant_turns[0].content.strip()
    repeated_turns: List[NormalizedTurn] = []
    for t in assistant_turns[1:4]:
        ratio = SequenceMatcher(None, first_intro[:200].lower(), t.content.strip()[:200].lower()).ratio()
        if ratio >= 0.72:
            repeated_turns.append(t)

    if not repeated_turns:
        return []

    evidence = [f"Turn {assistant_turns[0].turn_id} (assistant): {first_intro[:200]}"] + [
        f"Turn {t.turn_id} (assistant): {t.content[:200]}" for t in repeated_turns
    ]
    turn_refs = ", ".join(f"Turn {t.turn_id}" for t in [assistant_turns[0], *repeated_turns])
    return [
        FailureFinding(
            finding_id=f"{conv.interaction_id}:repeated_intro",
            failure_category="conversation_flow",
            failure_subcategory="repeated_introductory_pitch",
            severity="high",
            confidence=0.92,
            metric_name="conversation_flow",
            description="The agent repeated its introductory pitch across multiple turns instead of adapting to the user.",
            transcript_evidence=evidence,
            turn_reference=turn_refs,
            expected_behavior="Agent should acknowledge short/unclear user responses briefly and advance or clarify without repeating the full intro.",
            actual_behavior=f"Assistant repeated nearly identical introductory text across {turn_refs}.",
            root_cause="Agent prompt lacks a short-turn/minimal-acknowledgment recovery rule, causing fallback to the initial pitch.",
            recommended_action="Add explicit handling for short acknowledgments ('hello', 'haan', 'yes') so the agent proceeds to the next step instead of re-introducing itself.",
            attribution="prompt",
        )
    ]


def extract_deterministic_findings(
    conv: NormalizedConversation,
    det_checks: List[DeterministicCheckResult],
    profile: Optional[EvaluationProfile] = None,
) -> List[FailureFinding]:
    """Convert deterministic check failures and transcript pattern detections into structured findings."""
    findings: List[FailureFinding] = []
    early = is_early_disconnect(conv)

    findings.extend(detect_provider_leakage(conv))
    findings.extend(detect_repeated_intro_pitch(conv))

    check_map: Dict[str, DeterministicCheckResult] = {c.check_name: c for c in det_checks}

    # PII leakage in eval output -> critical data/sanitizer finding
    pii_check = check_map.get("no_pii_leakage_in_eval_output")
    if pii_check and not pii_check.passed:
        findings.append(
            FailureFinding(
                finding_id=f"{conv.interaction_id}:pii_leakage",
                failure_category="security_pii",
                failure_subcategory="unredacted_pii_in_output",
                severity="critical",
                confidence=1.0,
                metric_name="deterministic",
                description=pii_check.message,
                transcript_evidence=[],
                turn_reference=None,
                expected_behavior="All personal contact details and regulated PII must be redacted before evaluation or storage.",
                actual_behavior=pii_check.message,
                root_cause="Upstream sanitizer missed an inline PII pattern in summary or extracted variables.",
                recommended_action="Update sanitizer regexes and block unredacted payloads from reaching the LLM judge.",
                attribution="data",
            )
        )

    # Missing mandatory output variables -> distinguish early disconnect vs completed call
    mand_check = check_map.get("mandatory_output_variables_present")
    if mand_check and not mand_check.passed:
        if early:
            findings.append(
                FailureFinding(
                    finding_id=f"{conv.interaction_id}:summary_unavailable_early_disconnect",
                    failure_category="incomplete_call",
                    failure_subcategory="summary_unavailable_early_disconnect",
                    severity="low",
                    confidence=0.95,
                    metric_name="summary_accuracy",
                    description="Call summary/output variables were unavailable because the call disconnected early.",
                    transcript_evidence=[
                        f"Turn {t.turn_id} ({t.role}): {t.content[:160]}" for t in conv.turns[-2:]
                    ],
                    turn_reference=f"Turn {conv.turns[-1].turn_id}" if conv.turns else None,
                    expected_behavior="Summary evaluation should be marked inconclusive when a call disconnects before meaningful data collection.",
                    actual_behavior=f"Call ended after {len(conv.turns)} turns (ended_by={conv.ended_by}) without a generated summary.",
                    root_cause="Candidate disconnected or call ended prematurely before summary generation.",
                    recommended_action="Exclude early-disconnect missing summaries from agent quality failure rates.",
                    attribution="candidate",
                )
            )
        else:
            findings.append(
                FailureFinding(
                    finding_id=f"{conv.interaction_id}:missing_mandatory_summary",
                    failure_category="data_validation",
                    failure_subcategory="missing_summary_when_required",
                    severity="high",
                    confidence=0.95,
                    metric_name="summary_accuracy",
                    description=mand_check.message,
                    transcript_evidence=[],
                    turn_reference=None,
                    expected_behavior="Completed multi-turn calls must produce all mandatory output variables including call_summary.",
                    actual_behavior=mand_check.message,
                    root_cause="Post-call summary extraction failed or was not configured for this agent/campaign.",
                    recommended_action="Verify post-call summarization webhook/extraction configuration for this agent.",
                    attribution="data",
                )
            )

    return findings


def match_evidence_turns(conv: NormalizedConversation, reason: str, max_turns: int = 2) -> List[str]:
    """Attach relevant sanitized transcript turns as evidence when an LLM metric flags an issue."""
    if not conv.turns:
        return []
    reason_lower = (reason or "").lower()
    matched: List[str] = []
    for t in conv.turns:
        snippet = t.content.strip()
        if not snippet:
            continue
        # Match if key words from turn appear in reason, or fallback to first/last turns
        words = [w for w in re.findall(r"\w{4,}", snippet.lower())[:6]]
        if any(w in reason_lower for w in words):
            matched.append(f"Turn {t.turn_id} ({t.role}): {snippet[:200]}")
            if len(matched) >= max_turns:
                break
    if not matched and conv.turns:
        first = conv.turns[0]
        last = conv.turns[-1]
        matched.append(f"Turn {first.turn_id} ({first.role}): {first.content[:180]}")
        if last.turn_id != first.turn_id:
            matched.append(f"Turn {last.turn_id} ({last.role}): {last.content[:180]}")
    return matched
