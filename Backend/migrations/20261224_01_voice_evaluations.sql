-- ============================================================================
-- Migration: 20261224_01_voice_evaluations.sql
-- Description: Creates tables for DeepEval + Gemini voice-agent evaluation
--              profiles, evaluation runs, and per-metric evaluation results.
--              Keeps operational call records independent of evaluation data.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

-- ============================================================================
-- 1. VOICE EVALUATION PROFILES (Versioned evaluation criteria per agent/campaign)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_evaluation_profiles (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    name                    TEXT NOT NULL,
    version                 TEXT NOT NULL DEFAULT '1.0.0',
    agent_id                TEXT NULL,
    campaign_id             TEXT NULL,
    agent_prompt            TEXT NULL,
    guardrails              JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_questions      JSONB NOT NULL DEFAULT '[]'::jsonb,
    expected_flow_steps     JSONB NOT NULL DEFAULT '[]'::jsonb,
    language_requirements   TEXT NULL,
    summary_required_fields JSONB NOT NULL DEFAULT '["call_summary"]'::jsonb,
    thresholds              JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active               BOOLEAN NOT NULL DEFAULT true,
    created_by              UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_voice_eval_profiles_company_name_ver UNIQUE (company_id, name, version)
);

CREATE INDEX IF NOT EXISTS idx_voice_eval_profiles_company_agent
    ON public.voice_evaluation_profiles(company_id, agent_id, is_active);

-- ============================================================================
-- 2. VOICE EVALUATION RUNS (Batch / Single / Agent / Campaign run tracking)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_evaluation_runs (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    agent_id                TEXT NULL,
    campaign_id             TEXT NULL,
    profile_name            TEXT NOT NULL,
    profile_version         TEXT NOT NULL,
    judge_model             TEXT NOT NULL,
    trigger_type            TEXT NOT NULL DEFAULT 'manual_batch'
                                CHECK (trigger_type IN ('single_interaction', 'manual_batch', 'agent_batch', 'campaign_batch', 'rerun')),
    status                  TEXT NOT NULL DEFAULT 'pending'
                                CHECK (status IN ('pending', 'running', 'completed', 'failed')),
    total_interactions      INTEGER NOT NULL DEFAULT 0,
    completed_interactions  INTEGER NOT NULL DEFAULT 0,
    failed_interactions     INTEGER NOT NULL DEFAULT 0,
    passed_interactions     INTEGER NOT NULL DEFAULT 0,
    pass_rate               NUMERIC(5,2) NULL,
    summary_json            JSONB NULL,
    error_message           TEXT NULL,
    initiated_by_user_id    UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    started_at              TIMESTAMPTZ NULL,
    completed_at            TIMESTAMPTZ NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now())
);

CREATE INDEX IF NOT EXISTS idx_voice_eval_runs_company_created
    ON public.voice_evaluation_runs(company_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_voice_eval_runs_status
    ON public.voice_evaluation_runs(status, created_at DESC);

-- ============================================================================
-- 3. VOICE EVALUATION RESULTS (Per-interaction, per-metric DeepEval + deterministic results)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_evaluation_results (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    run_id                  UUID NULL REFERENCES public.voice_evaluation_runs(id) ON DELETE SET NULL,
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    interaction_id          TEXT NOT NULL,
    execution_id            UUID NULL REFERENCES public.voiceagent_call_executions(id) ON DELETE SET NULL,
    agent_id                TEXT NULL,
    campaign_id             TEXT NULL,
    profile_name            TEXT NOT NULL,
    profile_version         TEXT NOT NULL,
    judge_model             TEXT NOT NULL,
    metric_name             TEXT NOT NULL,
    score                   NUMERIC(5,4) NULL,
    threshold               NUMERIC(5,4) NOT NULL DEFAULT 0.7000,
    passed                  BOOLEAN NULL,
    inconclusive            BOOLEAN NOT NULL DEFAULT false,
    reason                  TEXT NOT NULL DEFAULT '',
    evidence                JSONB NOT NULL DEFAULT '[]'::jsonb,
    status                  TEXT NOT NULL DEFAULT 'completed'
                                CHECK (status IN ('pending', 'running', 'completed', 'failed', 'inconclusive')),
    overall_passed          BOOLEAN NULL,
    deterministic_passed    BOOLEAN NOT NULL DEFAULT true,
    deterministic_checks    JSONB NOT NULL DEFAULT '[]'::jsonb,
    critical_violations     JSONB NOT NULL DEFAULT '[]'::jsonb,
    skipped_questions       JSONB NOT NULL DEFAULT '[]'::jsonb,
    error_message           TEXT NULL,
    evaluated_at            TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_voice_eval_results_interaction_profile_metric
        UNIQUE (interaction_id, profile_name, profile_version, metric_name)
);

CREATE INDEX IF NOT EXISTS idx_voice_eval_results_company_eval_at
    ON public.voice_evaluation_results(company_id, evaluated_at DESC);

CREATE INDEX IF NOT EXISTS idx_voice_eval_results_interaction
    ON public.voice_evaluation_results(interaction_id);

CREATE INDEX IF NOT EXISTS idx_voice_eval_results_agent_campaign
    ON public.voice_evaluation_results(company_id, agent_id, campaign_id);

CREATE INDEX IF NOT EXISTS idx_voice_eval_results_metric_passed
    ON public.voice_evaluation_results(company_id, metric_name, passed);

-- ============================================================================
-- 4. ROW-LEVEL SECURITY (Tenant isolation matching Lucid voice tables)
-- ============================================================================
ALTER TABLE public.voice_evaluation_profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_evaluation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.voice_evaluation_results ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_eval_profiles_select ON public.voice_evaluation_profiles;
CREATE POLICY rls_voice_eval_profiles_select
    ON public.voice_evaluation_profiles FOR SELECT TO authenticated
    USING (public.is_super_admin() OR public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_eval_profiles_manage ON public.voice_evaluation_profiles;
CREATE POLICY rls_voice_eval_profiles_manage
    ON public.voice_evaluation_profiles FOR ALL TO authenticated
    USING (public.is_super_admin() OR public.is_company_admin(company_id))
    WITH CHECK (public.is_super_admin() OR public.is_company_admin(company_id));

DROP POLICY IF EXISTS rls_voice_eval_runs_select ON public.voice_evaluation_runs;
CREATE POLICY rls_voice_eval_runs_select
    ON public.voice_evaluation_runs FOR SELECT TO authenticated
    USING (public.is_super_admin() OR public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_eval_results_select ON public.voice_evaluation_results;
CREATE POLICY rls_voice_eval_results_select
    ON public.voice_evaluation_results FOR SELECT TO authenticated
    USING (public.is_super_admin() OR public.can_access_company(company_id));

COMMIT;
