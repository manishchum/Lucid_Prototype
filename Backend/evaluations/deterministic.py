from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from security.pii_firewall import _HARD_PII_PATTERNS
from evaluations.findings import is_early_disconnect
from evaluations.models import DeterministicCheckResult, EvaluationProfile, NormalizedConversation

_VALID_COMPLETION_STATUSES = frozenset({"completed", "partial", "failed", "queued"})
_VALID_CONNECTIVITY_STATUSES = frozenset({"connected", "busy", "no_answer", "failed"})
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?:\+\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?)?\d{3,5}[-.\s]?\d{4,5}\b")


def run_deterministic_validations(
    conv: NormalizedConversation,
    profile: Optional[EvaluationProfile] = None,
) -> List[DeterministicCheckResult]:
    """Run ordinary Python validations separately from DeepEval LLM judge scores."""
    checks: List[DeterministicCheckResult] = []

    # 1. Interaction identifier present
    has_id = bool(conv.interaction_id and conv.interaction_id.strip())
    checks.append(
        DeterministicCheckResult(
            check_name="interaction_identifier_present",
            passed=has_id,
            severity="critical",
            message="Interaction ID is present." if has_id else "Missing interaction_id.",
        )
    )

    # 2. Transcript non-empty and multi-turn
    turn_count = len(conv.turns)
    checks.append(
        DeterministicCheckResult(
            check_name="transcript_non_empty",
            passed=turn_count > 0,
            severity="critical",
            message=f"Transcript contains {turn_count} turns." if turn_count > 0 else "Transcript is empty.",
            details={"turn_count": turn_count},
        )
    )

    # 3. Completion status validity
    comp = conv.completion_status
    comp_valid = comp is None or str(comp).strip().lower() in _VALID_COMPLETION_STATUSES
    checks.append(
        DeterministicCheckResult(
            check_name="valid_completion_status",
            passed=comp_valid,
            severity="critical",
            message=f"Completion status '{comp}' is valid." if comp_valid else f"Invalid completion_status: '{comp}'.",
            details={"completion_status": comp},
        )
    )

    # 4. Connectivity status validity
    conn = conv.connectivity_status
    conn_valid = conn is None or str(conn).strip().lower() in _VALID_CONNECTIVITY_STATUSES
    checks.append(
        DeterministicCheckResult(
            check_name="valid_connectivity_status",
            passed=conn_valid,
            severity="warning",
            message=f"Connectivity status '{conn}' is valid." if conn_valid else f"Invalid connectivity_status: '{conn}'.",
            details={"connectivity_status": conn},
        )
    )

    # 5. Mandatory output variables present (only required on non-early-disconnect completed calls)
    required_fields = (profile.summary_required_fields if profile else None) or ["call_summary"]
    early = is_early_disconnect(conv)
    missing_fields: List[str] = []
    if turn_count >= 2 and not early:
        for field in required_fields:
            val = conv.call_summary if field == "call_summary" else conv.extracted_variables.get(field)
            if val is None or (isinstance(val, str) and not val.strip()):
                missing_fields.append(field)
    checks.append(
        DeterministicCheckResult(
            check_name="mandatory_output_variables_present",
            passed=len(missing_fields) == 0,
            severity="warning" if missing_fields else "info",
            message=(
                "Summary/output variables skipped due to early disconnection."
                if early and turn_count >= 2
                else (
                    "All mandatory output variables are present."
                    if not missing_fields
                    else f"Missing mandatory output variables: {', '.join(missing_fields)}"
                )
            ),
            details={"missing_fields": missing_fields, "early_disconnect": early},
        )
    )

    # 6. JSON structure validity for JSON-encoded variables (e.g., requirements_json)
    invalid_json_keys: List[str] = []
    for key, val in conv.extracted_variables.items():
        if key.endswith("_json") and isinstance(val, str) and val.strip():
            try:
                parsed = json.loads(val)
                if not isinstance(parsed, (list, dict)):
                    invalid_json_keys.append(key)
            except (json.JSONDecodeError, TypeError):
                invalid_json_keys.append(key)
    checks.append(
        DeterministicCheckResult(
            check_name="valid_json_structures",
            passed=len(invalid_json_keys) == 0,
            severity="critical" if invalid_json_keys else "info",
            message=(
                "All JSON-encoded variables are valid."
                if not invalid_json_keys
                else f"Invalid JSON in variables: {', '.join(invalid_json_keys)}"
            ),
            details={"invalid_json_keys": invalid_json_keys},
        )
    )

    # 7. Data types & numeric bounds (treat standard unanswered placeholders as null)
    _NULL_PLACEHOLDERS = {
        "",
        "-",
        "n/a",
        "na",
        "none",
        "null",
        "not stated",
        "not mentioned",
        "not applicable",
        "not provided",
        "unknown",
    }
    type_errors: List[str] = []
    if conv.duration_seconds is not None and conv.duration_seconds < 0:
        type_errors.append("duration_seconds < 0")
    for num_key in ("requirements_total", "relevant_experience", "total_experience"):
        if num_key in conv.extracted_variables and conv.extracted_variables[num_key] is not None:
            val = conv.extracted_variables[num_key]
            if isinstance(val, str) and val.strip().lower() in _NULL_PLACEHOLDERS:
                continue
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                try:
                    float(val)
                except (TypeError, ValueError):
                    type_errors.append(f"{num_key} is not numeric")
    checks.append(
        DeterministicCheckResult(
            check_name="valid_data_types",
            passed=len(type_errors) == 0,
            severity="warning" if type_errors else "info",
            message="All field data types are valid." if not type_errors else f"Data type violations: {', '.join(type_errors)}",
            details={"type_errors": type_errors},
        )
    )

    # 8. PII leakage check on sanitized output (ensures no unredacted PII remains in eval output)
    pii_leaks: List[str] = []
    serialized_output = json.dumps(
        {
            "call_summary": conv.call_summary,
            "extracted_variables": conv.extracted_variables,
        },
        ensure_ascii=False,
    )
    if _EMAIL_RE.search(serialized_output):
        pii_leaks.append("email")
    if _PHONE_RE.search(serialized_output):
        pii_leaks.append("phone_number")
    for label, pattern, _ in _HARD_PII_PATTERNS:
        if pattern.search(serialized_output):
            pii_leaks.append(label)

    checks.append(
        DeterministicCheckResult(
            check_name="no_pii_leakage_in_eval_output",
            passed=len(pii_leaks) == 0,
            severity="critical" if pii_leaks else "info",
            message=(
                "No unredacted PII detected in evaluation payload."
                if not pii_leaks
                else f"Unredacted PII detected in evaluation payload: {', '.join(pii_leaks)}"
            ),
            details={"pii_types": pii_leaks},
        )
    )

    return checks
