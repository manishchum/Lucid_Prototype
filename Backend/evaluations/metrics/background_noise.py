from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any, Dict, Optional

import httpx
from deepeval.test_case import ConversationalTestCase

from evaluations.config import EvaluationConfig
from evaluations.models import EvaluationProfile, FailureFinding, MetricResult, NormalizedConversation
from services.voice.sarvam_service import SarvamService
from utils.supabase_client import supabase_admin

METRIC_NAME = "background_noise"
logger = logging.getLogger(__name__)


def _detect_audio_mime(audio_bytes: bytes) -> str:
    if audio_bytes.startswith(b"ID3") or audio_bytes[:2] == b"\xff\xfb":
        return "audio/mp3"
    if audio_bytes.startswith(b"OggS"):
        return "audio/ogg"
    return "audio/wav"


async def _fetch_recording_bytes(conv: NormalizedConversation) -> Optional[bytes]:
    """Fetch call recording audio from Supabase storage or Sarvam API."""
    try:
        ex_resp = (
            supabase_admin.table("voiceagent_call_executions")
            .select("recording_storage_path, recording_url")
            .eq("interaction_id", conv.interaction_id)
            .limit(1)
            .execute()
        )
        row = (ex_resp.data or [None])[0]
        if row:
            if row.get("recording_storage_path"):
                data = supabase_admin.storage.from_("voice-recordings").download(
                    str(row["recording_storage_path"])
                )
                if isinstance(data, (bytes, bytearray)) and len(data) > 0:
                    return bytes(data)
            elif row.get("recording_url"):
                async with httpx.AsyncClient(timeout=30.0) as client:
                    resp = await client.get(str(row["recording_url"]))
                    if resp.status_code == 200 and resp.content:
                        return resp.content
    except Exception as exc:
        logger.debug("DB/storage recording fetch skipped for %s: %s", conv.interaction_id, exc)

    if conv.agent_id:
        try:
            audio_bytes = await SarvamService().get_interaction_recording(
                app_id=conv.agent_id,
                interaction_id=conv.interaction_id,
            )
            if audio_bytes:
                return audio_bytes
        except Exception as exc:
            logger.warning("Sarvam recording fetch failed for %s: %s", conv.interaction_id, exc)

    return None


def _parse_json_response(text: str) -> Dict[str, Any]:
    cleaned = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    return json.loads(cleaned)


async def evaluate_background_noise(
    *,
    test_case: ConversationalTestCase,
    conv: NormalizedConversation,
    profile: EvaluationProfile,
    model: Any,
) -> MetricResult:
    """Evaluate acoustic background noise directly from the call recording audio."""
    del test_case, model  # Audio-only evaluation; transcript is not used
    threshold = profile.thresholds.get(METRIC_NAME, 0.2)

    audio_bytes = await _fetch_recording_bytes(conv)
    if not audio_bytes:
        return MetricResult(
            metric_name=METRIC_NAME,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.9,
            reason="Inconclusive: no call recording audio available for background noise analysis.",
        )

    cfg = EvaluationConfig()
    api_key = cfg.get_gemini_api_key()
    mime_type = _detect_audio_mime(audio_bytes)
    encoded_audio = base64.b64encode(audio_bytes).decode("ascii")

    prompt = (
        "Listen carefully to this voice call recording and evaluate ONLY the acoustic audio quality "
        "and background noise level.\n"
        "Score from 0.0 to 1.0:\n"
        "- 0.9 to 1.0: Clean audio, minimal or no background noise.\n"
        "- 0.7 to 0.89: Mild ambient noise that does not interfere with speech clarity.\n"
        "- 0.4 to 0.69: Noticeable background noise (traffic, chatter, fan/static, echo) affecting clarity.\n"
        "- 0.0 to 0.39: Severe background noise or distortion making speech difficult to understand.\n\n"
        "Respond strictly with JSON:\n"
        '{"score": <float 0.0-1.0>, "noise_level": "none|low|moderate|high", '
        '"noise_sources": [<strings>], "reason": "<1-2 sentence acoustic summary>"}'
    )

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{cfg.gemini_model}:generateContent?key={api_key}"
    )
    payload = {
        "contents": [
            {
                "parts": [
                    {"inline_data": {"mime_type": mime_type, "data": encoded_audio}},
                    {"text": prompt},
                ]
            }
        ],
        "generationConfig": {
            "temperature": cfg.temperature,
            "responseMimeType": "application/json",
        },
    }

    async with httpx.AsyncClient(timeout=cfg.timeout_seconds) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        body = resp.json()

    raw_text = (
        body.get("candidates", [{}])[0]
        .get("content", {})
        .get("parts", [{}])[0]
        .get("text", "{}")
    )
    parsed = _parse_json_response(raw_text)

    score_raw = parsed.get("score", 1.0)
    score = max(0.0, min(1.0, float(score_raw)))
    passed = score >= threshold
    reason = str(parsed.get("reason") or "Acoustic background noise evaluated from call recording.").strip()
    noise_level = str(parsed.get("noise_level") or "unknown")

    findings = []
    if not passed:
        findings.append(
            FailureFinding(
                finding_id=f"{conv.interaction_id}:background_noise",
                failure_category="audio_quality",
                failure_subcategory="excessive_background_noise",
                severity="high" if score < 0.4 else "medium",
                confidence=0.88,
                metric_name=METRIC_NAME,
                description=f"Detected {noise_level} background noise in call audio. {reason}",
                transcript_evidence=[],
                expected_behavior="Call audio should be clear enough for reliable STT and voice interaction.",
                actual_behavior=reason[:300],
                root_cause="Acoustic background noise or line interference present in the call recording.",
                recommended_action="Check caller environment, telephony audio codec/noise suppression, or flag noisy calls for retry.",
                attribution="candidate",
            )
        )

    return MetricResult(
        metric_name=METRIC_NAME,
        score=round(score, 3),
        threshold=threshold,
        passed=passed,
        status="PASS" if passed else "FAIL",
        inconclusive=False,
        confidence=0.88,
        reason=reason,
        evidence=[],
        findings=findings,
    )
