-- ============================================================================
-- Migration: 20270102_01_voice_evaluation_metrics.sql
-- Description: Dedicated table for DB-driven voice evaluation metrics and prompts.
--              Only rows with is_active = true are used to evaluate calls and
--              displayed in the frontend Metric Performance view.
-- Execution:   Review and run in Supabase SQL Editor.
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.voice_evaluation_metrics (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id        UUID NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    metric_name       TEXT NOT NULL,
    display_name      TEXT NOT NULL,
    description       TEXT NULL,
    evaluator_type    TEXT NOT NULL DEFAULT 'llm_transcript'
                          CHECK (evaluator_type IN ('llm_transcript', 'summary_comparison', 'audio')),
    prompt            TEXT NOT NULL,
    threshold         NUMERIC(5,4) NOT NULL DEFAULT 0.7000
                          CHECK (threshold >= 0.0 AND threshold <= 1.0),
    blocking          BOOLEAN NOT NULL DEFAULT true,
    severity_on_fail  TEXT NOT NULL DEFAULT 'medium'
                          CHECK (severity_on_fail IN ('critical', 'high', 'medium', 'low')),
    failure_category  TEXT NOT NULL DEFAULT 'custom_rule_violation',
    sort_order        INTEGER NOT NULL DEFAULT 0,
    is_active         BOOLEAN NOT NULL DEFAULT true,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now())
);

-- Prevent duplicate metric_name within global scope (company_id IS NULL) or within a company
CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_eval_metrics_global_name
    ON public.voice_evaluation_metrics (metric_name)
    WHERE company_id IS NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_eval_metrics_company_name
    ON public.voice_evaluation_metrics (company_id, metric_name)
    WHERE company_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_eval_metrics_active
    ON public.voice_evaluation_metrics (company_id, is_active, sort_order);

-- Row-Level Security
ALTER TABLE public.voice_evaluation_metrics ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_eval_metrics_select ON public.voice_evaluation_metrics;
CREATE POLICY rls_voice_eval_metrics_select
    ON public.voice_evaluation_metrics FOR SELECT TO authenticated
    USING (
        company_id IS NULL
        OR public.is_super_admin()
        OR public.can_access_company(company_id)
    );

DROP POLICY IF EXISTS rls_voice_eval_metrics_manage ON public.voice_evaluation_metrics;
CREATE POLICY rls_voice_eval_metrics_manage
    ON public.voice_evaluation_metrics FOR ALL TO authenticated
    USING (
        public.is_super_admin()
        OR (company_id IS NOT NULL AND public.is_company_admin(company_id))
    )
    WITH CHECK (
        public.is_super_admin()
        OR (company_id IS NOT NULL AND public.is_company_admin(company_id))
    );

COMMIT;
