"""One-time script to convert existing stored reports in Supabase to bulleted pointers.

Preserves all headings, metadata, JSON wrappers, wording, and tonality.
Supports --dry-run (default) and --apply.
"""
import argparse
import json
import re
import sys
from pathlib import Path
from typing import List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from utils.supabase_client import supabase_admin as supabase
from utils.redis_client import redis_client

ABBREVIATIONS = {
    "e.g.", "i.e.", "etc.", "vs.", "dr.", "mr.", "ms.",
    "mrs.", "prof.", "sr.", "jr.", "inc.", "ltd.", "no.",
}


def split_sentences(text: str) -> List[str]:
    """Split prose into sentences without breaking abbreviations or decimals."""
    if not text or not text.strip():
        return []
    sentences: List[str] = []
    current = ""
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        current += ch
        if ch in ".!?":
            next_ch = text[i + 1] if i + 1 < n else ""
            after_space = text[i + 2] if i + 2 < n else ""
            if next_ch == " " and after_space and re.match(r'[A-Z0-9"\'(]', after_space):
                word_match = re.search(r"([A-Za-z.]+)$", current)
                last_word = word_match.group(1).lower() if word_match else ""
                if not (ch == "." and last_word in ABBREVIATIONS):
                    trimmed = current.strip()
                    if trimmed:
                        sentences.append(trimmed)
                    current = ""
                    i += 2
                    continue
        i += 1
    if current.strip():
        sentences.append(current.strip())
    return sentences


def convert_markdown_report(text: str, bullet_prefix: str = "- ") -> str:
    """Convert prose paragraphs in a markdown assessment report into bullets."""
    if not text or not text.strip():
        return text

    out_lines: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            out_lines.append("")
            continue

        # Preserve headings, horizontal rules, and key-value metadata lines
        if (
            line.startswith("#")
            or re.match(r"^[-=·]{3,}$", line)
            or re.match(r"^\*\*(Assessment|Score|Module|Date)\s*:\*\*", line, re.I)
        ):
            out_lines.append(line)
            continue

        # Already a bullet or numbered item
        if re.match(r"^[-•*]\s+", line) or re.match(r"^\d+[.)]\s+", line):
            out_lines.append(line)
            continue

        for sent in split_sentences(line):
            out_lines.append(f"{bullet_prefix}{sent}")

    return "\n".join(out_lines)


def convert_learning_style_report_text(report_text: str) -> str:
    """Convert prose paragraphs in a Learning Style report into '- ' bullets."""
    if not report_text or not report_text.strip():
        return report_text

    out_lines: List[str] = []
    for raw_line in report_text.splitlines():
        line = raw_line.strip()
        if not line:
            out_lines.append("")
            continue

        # Preserve title, numbered section headers, subheaders ending with ':', or dividers
        if (
            re.match(r"^Title:", line, re.I)
            or re.match(r"^Here is your personalized learning style report:", line, re.I)
            or re.match(r"^\d+\.\s+.+?:\s*$", line)
            or (re.match(r"^(?![-•*]).+?:\s*$", line) and len(line) < 100)
            or re.match(r"^[-=·]+$", line)
        ):
            out_lines.append(line)
            continue

        if re.match(r"^[-•*]\s+", line):
            out_lines.append(line)
            continue

        for sent in split_sentences(line):
            out_lines.append(f"- {sent}")

    return "\n".join(out_lines)


def convert_gpt_analysis(gpt_analysis: str) -> str:
    """Handle raw text, JSON, or ```json ... ``` wrapped learning style analysis."""
    if not gpt_analysis or not gpt_analysis.strip():
        return gpt_analysis

    # Case 1: ```json ... ``` fenced block
    fenced = re.search(r"(```json\s*)([\s\S]*?)(\s*```)", gpt_analysis)
    if fenced:
        try:
            parsed = json.loads(fenced.group(2))
            if isinstance(parsed, dict) and isinstance(parsed.get("report"), str):
                parsed["report"] = convert_learning_style_report_text(parsed["report"])
                new_json = json.dumps(parsed, ensure_ascii=False, indent=2)
                return (
                    gpt_analysis[: fenced.start()]
                    + fenced.group(1)
                    + new_json
                    + fenced.group(3)
                    + gpt_analysis[fenced.end():]
                )
        except Exception:
            pass

    # Case 2: Raw JSON string
    stripped = gpt_analysis.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict) and isinstance(parsed.get("report"), str):
                parsed["report"] = convert_learning_style_report_text(parsed["report"])
                return json.dumps(parsed, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # Case 3: Plain text
    return convert_learning_style_report_text(gpt_analysis)


def convert_roleplay_text(text: str) -> str:
    """Convert roleplay summary or parameter feedback to '• ' newline-separated bullets."""
    if not text or not text.strip():
        return text

    bullets: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if re.match(r"^[-•*]\s+", line):
            clean = re.sub(r"^[-•*]\s+", "", line).strip()
            if clean:
                bullets.append(f"• {clean}")
        else:
            for sent in split_sentences(line):
                bullets.append(f"• {sent}")

    return "\n".join(bullets)


def process_employee_assessments(apply: bool) -> int:
    res = supabase.table("employee_assessments").select("employee_assessment_id, feedback").execute()
    rows = res.data or []
    updated = 0
    for row in rows:
        fb = row.get("feedback")
        if not fb or not isinstance(fb, str):
            continue
        new_fb = convert_markdown_report(fb, bullet_prefix="- ")
        if new_fb != fb:
            updated += 1
            if updated <= 2:
                print(f"[employee_assessments] sample id={row['employee_assessment_id']}:\n  BEFORE: {fb[:140]!r}\n  AFTER:  {new_fb[:140]!r}")
            if apply:
                supabase.table("employee_assessments").update({"feedback": new_fb}).eq(
                    "employee_assessment_id", row["employee_assessment_id"]
                ).execute()
    print(f"employee_assessments: scanned={len(rows)}, {'updated' if apply else 'would_update'}={updated}")
    return updated


def process_learning_styles(apply: bool) -> int:
    res = supabase.table("employee_learning_style").select("user_id, gpt_analysis").execute()
    rows = res.data or []
    updated = 0
    for row in rows:
        ga = row.get("gpt_analysis")
        if not ga or not isinstance(ga, str):
            continue
        new_ga = convert_gpt_analysis(ga)
        if new_ga != ga:
            updated += 1
            if updated <= 2:
                print(f"[employee_learning_style] sample user_id={row['user_id']}:\n  BEFORE: {ga[:140]!r}\n  AFTER:  {new_ga[:140]!r}")
            if apply:
                supabase.table("employee_learning_style").update({"gpt_analysis": new_ga}).eq(
                    "user_id", row["user_id"]
                ).execute()
                if redis_client:
                    redis_client.delete(f"learning_style:{row['user_id']}")
    print(f"employee_learning_style: scanned={len(rows)}, {'updated' if apply else 'would_update'}={updated}")
    return updated


def process_roleplay_assessments(apply: bool) -> int:
    res = supabase.table("roleplay_assessments").select("id, summary, parameters").execute()
    rows = res.data or []
    updated = 0
    for row in rows:
        summary = row.get("summary")
        params = row.get("parameters")
        new_summary = convert_roleplay_text(summary) if isinstance(summary, str) else summary

        new_params = params
        params_changed = False
        if isinstance(params, list):
            new_params = []
            for p in params:
                if isinstance(p, dict) and isinstance(p.get("feedback"), str):
                    nf = convert_roleplay_text(p["feedback"])
                    if nf != p["feedback"]:
                        params_changed = True
                    new_params.append({**p, "feedback": nf})
                else:
                    new_params.append(p)
        elif isinstance(params, dict):
            new_params = {}
            for k, p in params.items():
                if isinstance(p, dict) and isinstance(p.get("feedback"), str):
                    nf = convert_roleplay_text(p["feedback"])
                    if nf != p["feedback"]:
                        params_changed = True
                    new_params[k] = {**p, "feedback": nf}
                else:
                    new_params[k] = p

        summary_changed = isinstance(summary, str) and new_summary != summary
        if summary_changed or params_changed:
            updated += 1
            if updated <= 2:
                print(f"[roleplay_assessments] sample id={row['id']} summary_changed={summary_changed} params_changed={params_changed}")
            if apply:
                payload = {}
                if summary_changed:
                    payload["summary"] = new_summary
                if params_changed:
                    payload["parameters"] = new_params
                supabase.table("roleplay_assessments").update(payload).eq("id", row["id"]).execute()

    print(f"roleplay_assessments: scanned={len(rows)}, {'updated' if apply else 'would_update'}={updated}")
    return updated


def main():
    parser = argparse.ArgumentParser(description="Convert stored reports to bulleted points.")
    parser.add_argument("--apply", action="store_true", help="Apply updates to Supabase (default is dry-run)")
    args = parser.parse_args()

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"=== Running convert_reports_to_bullets ({mode}) ===")
    process_employee_assessments(apply=args.apply)
    process_learning_styles(apply=args.apply)
    process_roleplay_assessments(apply=args.apply)


if __name__ == "__main__":
    main()
