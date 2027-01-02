from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any, Dict, Optional

import httpx
from deepeval.test_case import ConversationalTestCase

from evaluations.config import EvaluationConfig, evaluate_audio_with_llm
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
    prompt_override: Optional[str] = None,
    threshold_override: Optional[float] = None,
    metric_name_override: Optional[str] = None,
    provider_override: Optional[str] = None,
    model_override: Optional[str] = None,
) -> MetricResult:
    """Evaluate acoustic background noise directly from the call recording audio."""
    del test_case, model  # Audio-only evaluation; transcript is not used
    metric_name = metric_name_override or METRIC_NAME
    threshold = threshold_override if threshold_override is not None else profile.thresholds.get(metric_name, 0.3)

    audio_bytes = await _fetch_recording_bytes(conv)
    if not audio_bytes:
        return MetricResult(
            metric_name=metric_name,
            threshold=threshold,
            status="INCONCLUSIVE",
            inconclusive=True,
            confidence=0.9,
            reason="Inconclusive: no call recording audio available for background noise analysis.",
        )

    cfg = EvaluationConfig()
    mime_type = _detect_audio_mime(audio_bytes)
    prompt = (prompt_override or "").strip()
    if not prompt:
        return MetricResult(
            metric_name=metric_name,
            threshold=threshold,
            status="ERROR",
            inconclusive=True,
            confidence=0.0,
            error="Audio metric prompt is empty in voice_evaluation_metrics.",
            reason=f"Metric '{metric_name}' has no prompt configured in the database.",
        )

    raw_text = await evaluate_audio_with_llm(
        audio_bytes=audio_bytes,
        mime_type=mime_type,
        prompt=prompt,
        eval_config=cfg,
        provider=provider_override,
        model=model_override,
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
                finding_id=f"{conv.interaction_id}:{metric_name}",
                failure_category="audio_quality",
                failure_subcategory="excessive_background_noise",
                severity="high" if score < 0.4 else "medium",
                confidence=0.88,
                metric_name=metric_name,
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
        metric_name=metric_name,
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
