from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Optional

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")


@dataclass(frozen=True)
class EvaluationConfig:
    """Configuration for the DeepEval + Gemini evaluation judge (isolated from live voice-agent models)."""

    gemini_model: str = os.getenv("EVAL_GEMINI_MODEL", "gemini-2.5-flash")
    temperature: float = float(os.getenv("EVAL_GEMINI_TEMPERATURE", "0.0"))
    timeout_seconds: float = float(os.getenv("EVAL_TIMEOUT_SECONDS", "60.0"))
    max_retries: int = int(os.getenv("EVAL_MAX_RETRIES", "3"))
    concurrency: int = int(os.getenv("EVAL_CONCURRENCY", "3"))
    default_threshold: float = float(os.getenv("EVAL_DEFAULT_THRESHOLD", "0.7"))
    profile_name: str = os.getenv("EVAL_DEFAULT_PROFILE_NAME", "lucid_voice_default")
    profile_version: str = os.getenv("EVAL_DEFAULT_PROFILE_VERSION", "2.0.0")
    evaluator_version: str = os.getenv("EVAL_EVALUATOR_VERSION", "2.0.0")
    low_confidence_threshold: float = float(os.getenv("EVAL_LOW_CONFIDENCE_THRESHOLD", "0.6"))

    @staticmethod
    def get_gemini_api_key() -> str:
        import config as app_config

        api_key = (
            os.getenv("EVAL_GEMINI_API_KEY")
            or os.getenv("GEMINI_API_KEY")
            or getattr(app_config, "GEMINI_API_KEY", "")
            or ""
        ).strip()
        if not api_key:
            raise RuntimeError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in Backend/.env to run evaluations."
            )
        return api_key


def create_eval_gemini_model(eval_config: Optional[EvaluationConfig] = None):
    """Instantiate DeepEval's GeminiModel using Lucid's backend-only Gemini configuration."""
    from deepeval.models import GeminiModel

    cfg = eval_config or EvaluationConfig()
    api_key = cfg.get_gemini_api_key()
    return GeminiModel(
        model=cfg.gemini_model,
        api_key=api_key,
        temperature=cfg.temperature,
    )
