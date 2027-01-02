-- ============================================================================
-- Migration: 20270102_02_voice_evaluation_judge_provider.sql
-- Description: Adds optional per-metric and per-profile judge_provider and
--              judge_model columns for model-agnostic LLM evaluation.
--              API keys remain in Backend/.env (never stored in Postgres).
-- Execution:   Review and run in Supabase SQL Editor.
-- ============================================================================

BEGIN;

ALTER TABLE public.voice_evaluation_metrics
    ADD COLUMN IF NOT EXISTS judge_provider TEXT NULL,
    ADD COLUMN IF NOT EXISTS judge_model TEXT NULL;

ALTER TABLE public.voice_evaluation_metrics
    DROP CONSTRAINT IF EXISTS chk_voice_eval_metrics_judge_provider;

ALTER TABLE public.voice_evaluation_metrics
    ADD CONSTRAINT chk_voice_eval_metrics_judge_provider
    CHECK (judge_provider IS NULL OR judge_provider IN ('gemini', 'openai', 'anthropic', 'litellm'));

ALTER TABLE public.voice_evaluation_profiles
    ADD COLUMN IF NOT EXISTS judge_provider TEXT NULL,
    ADD COLUMN IF NOT EXISTS judge_model TEXT NULL;

ALTER TABLE public.voice_evaluation_profiles
    DROP CONSTRAINT IF EXISTS chk_voice_eval_profiles_judge_provider;

ALTER TABLE public.voice_evaluation_profiles
    ADD CONSTRAINT chk_voice_eval_profiles_judge_provider
    CHECK (judge_provider IS NULL OR judge_provider IN ('gemini', 'openai', 'anthropic', 'litellm'));

COMMIT;
