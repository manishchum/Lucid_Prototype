"""Utilities for safely parsing JSON returned by LLM providers."""

import json
import re
from typing import Any, Dict


def _strip_fences(raw: str) -> str:
    text = (raw or "").strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _balance_extract(text: str) -> str:
    """Extract the first balanced JSON object `{...}`, ignoring braces inside strings."""
    start = text.find("{")
    if start == -1:
        raise ValueError("No JSON object start '{' found")

    depth = 0
    in_string = False
    escaped = False

    for i in range(start, len(text)):
        ch = text[i]
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue

        if ch == '"':
            in_string = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return text[start : i + 1]

    raise ValueError("Unbalanced JSON braces in model output")


def _strip_trailing_commas(text: str) -> str:
    """Remove trailing commas before `}` or `]` outside of JSON string literals."""
    out: list[str] = []
    in_string = False
    escaped = False
    n = len(text)
    i = 0

    while i < n:
        ch = text[i]
        if in_string:
            out.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            i += 1
            continue

        if ch == '"':
            in_string = True
            out.append(ch)
            i += 1
            continue

        if ch == ",":
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j < n and text[j] in "}]":
                # Skip the trailing comma
                i += 1
                continue

        out.append(ch)
        i += 1

    return "".join(out)


def _strip_control_chars(text: str) -> str:
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text)


def parse_ai_json(raw: Any) -> Dict[str, Any]:
    """
    Parse a JSON object from an LLM response, tolerating markdown fences,
    surrounding prose, trailing commas, and stray control characters.
    Raises ValueError if no valid JSON object can be recovered.
    """
    if isinstance(raw, dict):
        return raw

    cleaned = _strip_fences(str(raw) if raw is not None else "")
    if not cleaned:
        raise ValueError("Model returned an empty response")

    candidates = [cleaned]
    try:
        extracted = _balance_extract(cleaned)
        if extracted != cleaned:
            candidates.insert(0, extracted)
    except ValueError:
        pass

    last_err: Exception | None = None
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            last_err = exc

        repaired = _strip_trailing_commas(_strip_control_chars(candidate))
        try:
            parsed = json.loads(repaired)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError as exc:
            last_err = exc

    raise ValueError(f"Could not parse AI output as JSON object ({last_err}): {cleaned[:400]!r}")
