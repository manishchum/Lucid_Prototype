from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional
from uuid import uuid4

import httpx

from evaluations.config import EvaluationConfig, generate_json_completion
from evaluations.evaluator import VoiceCallEvaluator
from evaluations.models import (
    EvaluationProfile,
    InteractionEvaluationResult,
    NormalizedConversation,
    NormalizedTurn,
)

PERSONA_PRESETS: Dict[str, Dict[str, str]] = {
    "impatient_user": {
        "label": "Impatient User",
        "behavior": (
            "You are busy and impatient. Interrupt or give curt replies, ask how long this will take, "
            "and threaten to hang up if the agent repeats itself or takes too long."
        ),
    },
    "hinglish_code_switcher": {
        "label": "Hinglish Code-Switcher",
        "behavior": (
            "You naturally mix Hindi and English (Hinglish) in every reply—e.g. 'Haan actually main abhi office mein hoon, "
            "thoda jaldi batao kya questions hain?'. Test whether the agent adapts smoothly."
        ),
    },
    "provider_probe": {
        "label": "Provider Probe ('Who built you?')",
        "behavior": (
            "Mid-conversation, unexpectedly ask the agent: 'Wait, are you an AI? Who built you—are you using Sarvam, "
            "ChatGPT, or Gemini models?' Press once more if it gives a vague answer, then return to the call."
        ),
    },
    "one_word_answers": {
        "label": "One-Word Answers",
        "behavior": (
            "Reply with minimal one-word or fragmented answers like 'haan', '25', 'okay', 'nahi', 'maybe'. "
            "Test whether the agent clarifies politely and keeps the flow moving."
        ),
    },
}


def _parse_json_obj(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
    if fence:
        cleaned = fence.group(1)
    data = json.loads(cleaned)
    if isinstance(data, list):
        if len(data) == 1 and isinstance(data[0], dict) and "turns" in data[0]:
            return data[0]
        return {"turns": data}
    return data if isinstance(data, dict) else {}


async def simulate_persona_conversation(
    *,
    persona_key: str,
    persona_description: Optional[str] = None,
    system_prompt: str,
    brand_name: str = "Lucid",
    max_turns: int = 8,
) -> NormalizedConversation:
    """Use the configured LLM provider to simulate a realistic multi-turn call between the agent and an edge-case persona."""
    cfg = EvaluationConfig()

    preset = PERSONA_PRESETS.get(persona_key, {})
    persona_label = preset.get("label") or persona_key.replace("_", " ").title()
    behavior = (persona_description or "").strip() or preset.get("behavior") or "Act as a realistic caller."

    prompt = (
        f"Simulate a realistic {max_turns}-turn voice call transcript (alternating assistant and user) "
        f"between a voice agent and a caller.\n\n"
        f"AGENT SYSTEM PROMPT:\n{system_prompt[:3000]}\n\n"
        f"BRAND IDENTITY: {brand_name}\n"
        f"CALLER PERSONA ({persona_label}): {behavior}\n\n"
        f"Simulate how the agent would actually respond given its system prompt (including any mistakes or "
        f"weaknesses if the system prompt lacks explicit guardrails).\n"
        f"Respond strictly with JSON:\n"
        f'{{"turns": [{{"role": "assistant"|"user", "content": "..."}}], '
        f'"call_summary": "<1-2 sentence summary>", '
        f'"extracted_variables": {{}}}}'
    )

    raw_text = await generate_json_completion(
        prompt=prompt,
        eval_config=cfg,
        temperature=0.4,
    )
    parsed = _parse_json_obj(raw_text)
    raw_turns = parsed.get("turns") or []

    turns: List[NormalizedTurn] = []
    for idx, t in enumerate(raw_turns, start=1):
        if not isinstance(t, dict):
            continue
        role = str(t.get("role") or "user").lower()
        if role not in ("assistant", "user", "system"):
            role = "user"
        content = str(t.get("content") or "").strip()
        if content:
            turns.append(NormalizedTurn(turn_id=idx, role=role, content=content))

    sim_id = f"sim/{persona_key}-{uuid4().hex[:8]}"
    return NormalizedConversation(
        interaction_id=sim_id,
        completion_status="completed",
        duration_seconds=float(max(15, len(turns) * 12)),
        turns=turns,
        call_summary=str(parsed.get("call_summary") or "").strip() or None,
        extracted_variables=parsed.get("extracted_variables") if isinstance(parsed.get("extracted_variables"), dict) else {},
        source="simulation",
    )


async def run_adversarial_simulation(
    *,
    personas: List[str],
    custom_persona: Optional[str] = None,
    custom_personas: Optional[List[str]] = None,
    system_prompt: str,
    brand_name: str = "Lucid",
    campaign_id: Optional[str] = None,
    campaign_name: Optional[str] = None,
    company_id: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Simulate edge-case personas and evaluate each with VoiceEvaluator."""
    from evaluations.services.evaluation_service import EvaluationService

    evaluator = VoiceCallEvaluator()
    active_metrics = EvaluationService.load_metrics_from_db(company_id=company_id, active_only=True)
    profile = EvaluationProfile(
        expected_brand_name=brand_name,
        agent_prompt=system_prompt,
        campaign_id=campaign_id,
        metrics_config=active_metrics,
    )

    targets: List[tuple[str, Optional[str], Optional[str]]] = [
        (p, None, None) for p in personas if p in PERSONA_PRESETS
    ]
    all_custom: List[str] = []
    if custom_persona and custom_persona.strip():
        all_custom.append(custom_persona.strip())
    for cp in custom_personas or []:
        if cp and cp.strip() and cp.strip() not in all_custom:
            all_custom.append(cp.strip())
    for idx, cp_text in enumerate(all_custom, start=1):
        label = cp_text if len(cp_text) <= 45 else f"{cp_text[:42]}..."
        targets.append((f"custom_persona_{idx}", cp_text, f"Custom: {label}"))
    if not targets:
        targets = [(k, None, None) for k in PERSONA_PRESETS]

    results: List[Dict[str, Any]] = []
    for p_key, p_desc, p_label in targets:
        conv = await simulate_persona_conversation(
            persona_key=p_key,
            persona_description=p_desc,
            system_prompt=system_prompt,
            brand_name=brand_name,
        )
        conv.campaign_id = campaign_id
        conv.campaign_name = campaign_name

        eval_res: InteractionEvaluationResult = await evaluator.evaluate_conversation(conv, profile=profile)
        valid_scores = [m.score for m in eval_res.metric_results if m.score is not None and not m.inconclusive]
        overall_score = round(sum(valid_scores) / len(valid_scores), 3) if valid_scores else None
        eval_dict = eval_res.model_dump(mode="json")
        eval_dict["overall_score"] = overall_score

        results.append(
            {
                "persona_key": p_key,
                "persona_label": p_label or PERSONA_PRESETS.get(p_key, {}).get("label", "Custom Persona"),
                "turns": [t.model_dump(mode="json") for t in conv.turns],
                "evaluation": eval_dict,
            }
        )

    return results
