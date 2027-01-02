from __future__ import annotations

import base64
import os
from dataclasses import dataclass
from typing import Any, Dict, Optional

import httpx

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

_DEFAULT_MODELS: Dict[str, str] = {
    "gemini": "gemini-2.5-flash",
    "openai": "gpt-4o-mini",
    "anthropic": "claude-3-5-sonnet-latest",
    "litellm": "gpt-4o-mini",
}


@dataclass(frozen=True)
class EvaluationConfig:
    """Model-agnostic configuration for DeepEval evaluation judges (isolated from live voice-agent models)."""

    provider: str = os.getenv("EVAL_LLM_PROVIDER", "gemini").strip().lower()
    model: str = (
        os.getenv("EVAL_LLM_MODEL")
        or os.getenv("EVAL_GEMINI_MODEL")
        or _DEFAULT_MODELS.get(os.getenv("EVAL_LLM_PROVIDER", "gemini").strip().lower(), "gemini-2.5-flash")
    )
    temperature: float = float(os.getenv("EVAL_LLM_TEMPERATURE") or os.getenv("EVAL_GEMINI_TEMPERATURE", "0.0"))
    base_url: Optional[str] = os.getenv("EVAL_LLM_BASE_URL") or None
    timeout_seconds: float = float(os.getenv("EVAL_TIMEOUT_SECONDS", "60.0"))
    max_retries: int = int(os.getenv("EVAL_MAX_RETRIES", "3"))
    concurrency: int = int(os.getenv("EVAL_CONCURRENCY", "3"))
    default_threshold: float = float(os.getenv("EVAL_DEFAULT_THRESHOLD", "0.7"))
    profile_name: str = os.getenv("EVAL_DEFAULT_PROFILE_NAME", "lucid_voice_default")
    profile_version: str = os.getenv("EVAL_DEFAULT_PROFILE_VERSION", "2.0.0")
    evaluator_version: str = os.getenv("EVAL_EVALUATOR_VERSION", "2.0.0")
    low_confidence_threshold: float = float(os.getenv("EVAL_LOW_CONFIDENCE_THRESHOLD", "0.6"))

    @property
    def gemini_model(self) -> str:
        """Backwards-compatible alias for the configured judge model."""
        return self.model

    def resolve_provider_and_model(
        self,
        provider_override: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> tuple[str, str]:
        prov = (provider_override or self.provider or "gemini").strip().lower()
        mod = (model_override or "").strip()
        if not mod:
            mod = self.model if prov == self.provider else _DEFAULT_MODELS.get(prov, self.model)
        return prov, mod

    def get_api_key(self, provider: Optional[str] = None) -> str:
        import config as app_config

        prov = (provider or self.provider or "gemini").strip().lower()
        if prov == "openai":
            api_key = (
                os.getenv("EVAL_OPENAI_API_KEY")
                or os.getenv("OPENAI_API_KEY")
                or os.getenv("EVAL_LLM_API_KEY")
                or getattr(app_config, "OPENAI_API_KEY", "")
                or ""
            ).strip()
            env_hint = "OPENAI_API_KEY"
        elif prov == "anthropic":
            api_key = (
                os.getenv("EVAL_ANTHROPIC_API_KEY")
                or os.getenv("ANTHROPIC_API_KEY")
                or os.getenv("EVAL_LLM_API_KEY")
                or getattr(app_config, "ANTHROPIC_API_KEY", "")
                or ""
            ).strip()
            env_hint = "ANTHROPIC_API_KEY"
        elif prov == "litellm":
            api_key = (
                os.getenv("EVAL_LLM_API_KEY")
                or os.getenv("OPENAI_API_KEY")
                or os.getenv("GEMINI_API_KEY")
                or os.getenv("ANTHROPIC_API_KEY")
                or ""
            ).strip()
            env_hint = "EVAL_LLM_API_KEY"
        else:
            api_key = (
                os.getenv("EVAL_GEMINI_API_KEY")
                or os.getenv("GEMINI_API_KEY")
                or os.getenv("EVAL_LLM_API_KEY")
                or getattr(app_config, "GEMINI_API_KEY", "")
                or ""
            ).strip()
            env_hint = "GEMINI_API_KEY"

        if not api_key:
            raise RuntimeError(
                f"{env_hint} is not configured for provider '{prov}'. Set {env_hint} in Backend/.env to run evaluations."
            )
        return api_key

    @staticmethod
    def get_gemini_api_key() -> str:
        """Backwards-compatible helper."""
        return EvaluationConfig().get_api_key("gemini")


def create_eval_judge_model(
    eval_config: Optional[EvaluationConfig] = None,
    *,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> Any:
    """Instantiate a model-agnostic DeepEval LLM judge (Gemini, OpenAI, Anthropic, or LiteLLM)."""
    cfg = eval_config or EvaluationConfig()
    prov, mod = cfg.resolve_provider_and_model(provider, model)
    api_key = cfg.get_api_key(prov)

    if prov == "openai":
        from deepeval.models import GPTModel

        kwargs: Dict[str, Any] = {
            "model": mod,
            "api_key": api_key,
            "temperature": cfg.temperature,
        }
        if cfg.base_url:
            kwargs["base_url"] = cfg.base_url
        return GPTModel(**kwargs)

    if prov == "anthropic":
        from deepeval.models import AnthropicModel

        return AnthropicModel(
            model=mod,
            _anthropic_api_key=api_key,
            temperature=cfg.temperature,
        )

    if prov == "litellm":
        from deepeval.models import LiteLLMModel

        kwargs = {
            "model": mod,
            "api_key": api_key,
            "temperature": cfg.temperature,
        }
        if cfg.base_url:
            kwargs["base_url"] = cfg.base_url
        return LiteLLMModel(**kwargs)

    from deepeval.models import GeminiModel

    return GeminiModel(
        model=mod,
        api_key=api_key,
        temperature=cfg.temperature,
    )


def create_eval_gemini_model(eval_config: Optional[EvaluationConfig] = None) -> Any:
    """Backwards-compatible alias for create_eval_judge_model."""
    return create_eval_judge_model(eval_config)


async def generate_json_completion(
    *,
    prompt: str,
    eval_config: Optional[EvaluationConfig] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    temperature: float = 0.2,
) -> str:
    """Provider-agnostic JSON text completion for simulator and structured LLM tasks."""
    cfg = eval_config or EvaluationConfig()
    prov, mod = cfg.resolve_provider_and_model(provider, model)
    api_key = cfg.get_api_key(prov)

    async with httpx.AsyncClient(timeout=cfg.timeout_seconds) as client:
        if prov == "openai":
            base = (cfg.base_url or "https://api.openai.com/v1").rstrip("/")
            resp = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": mod,
                    "temperature": temperature,
                    "response_format": {"type": "json_object"},
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            return str(resp.json()["choices"][0]["message"]["content"] or "{}")

        if prov == "anthropic":
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": mod,
                    "max_tokens": 4096,
                    "temperature": temperature,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            blocks = resp.json().get("content") or []
            return str(blocks[0].get("text", "{}") if blocks else "{}")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={api_key}"
        resp = await client.post(
            url,
            json={
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {
                    "temperature": temperature,
                    "responseMimeType": "application/json",
                },
            },
        )
        resp.raise_for_status()
        body = resp.json()
        return str(
            body.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "{}")
        )


async def evaluate_audio_with_llm(
    *,
    audio_bytes: bytes,
    mime_type: str,
    prompt: str,
    eval_config: Optional[EvaluationConfig] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
) -> str:
    """Provider-agnostic audio evaluation (supports Gemini inline_data and OpenAI input_audio)."""
    cfg = eval_config or EvaluationConfig()
    prov, mod = cfg.resolve_provider_and_model(provider, model)
    api_key = cfg.get_api_key(prov)
    encoded_audio = base64.b64encode(audio_bytes).decode("ascii")

    async with httpx.AsyncClient(timeout=cfg.timeout_seconds) as client:
        if prov == "openai":
            audio_fmt = "mp3" if "mp3" in mime_type else "wav"
            base = (cfg.base_url or "https://api.openai.com/v1").rstrip("/")
            audio_model = mod if "audio" in mod else "gpt-4o-audio-preview"
            resp = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                json={
                    "model": audio_model,
                    "temperature": cfg.temperature,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "input_audio", "input_audio": {"data": encoded_audio, "format": audio_fmt}},
                            ],
                        }
                    ],
                },
            )
            resp.raise_for_status()
            return str(resp.json()["choices"][0]["message"]["content"] or "{}")

        if prov != "gemini":
            raise RuntimeError(f"Audio evaluation is not supported for provider '{prov}'. Use 'gemini' or 'openai'.")

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mod}:generateContent?key={api_key}"
        resp = await client.post(
            url,
            json={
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
            },
        )
        resp.raise_for_status()
        body = resp.json()
        return str(
            body.get("candidates", [{}])[0]
            .get("content", {})
            .get("parts", [{}])[0]
            .get("text", "{}")
        )
