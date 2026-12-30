-- ============================================================================
-- Migration: 20261224_02_voice_evaluation_calibration_and_findings.sql
-- Description: Extends voice_evaluation_results with 4-state decision model,
--              confidence, early_disconnect, and structured findings; adds
--              voice_evaluation_calibrations for human review tracking.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

ALTER TABLE public.voice_evaluation_results
    ADD COLUMN IF NOT EXISTS evaluator_version TEXT NOT NULL DEFAULT '2.0.0',
    ADD COLUMN IF NOT EXISTS decision TEXT NOT NULL DEFAULT 'PASS'
        CHECK (decision IN ('PASS', 'FAIL', 'INCONCLUSIVE', 'REVIEW_REQUIRED')),
    ADD COLUMN IF NOT EXISTS confidence NUMERIC(4,3) NOT NULL DEFAULT 1.000,
    ADD COLUMN IF NOT EXISTS early_disconnect BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS findings JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS review_reasons JSONB NOT NULL DEFAULT '[]'::jsonb;

-- Preserve historical evaluation runs on re-evaluation instead of overwriting prior profile_version rows
ALTER TABLE public.voice_evaluation_results
    DROP CONSTRAINT IF EXISTS uq_voice_eval_results_interaction_profile_metric;

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_eval_results_run_interaction_metric
    ON public.voice_evaluation_results(run_id, interaction_id, metric_name)
    WHERE run_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_eval_results_decision
    ON public.voice_evaluation_results(company_id, decision, evaluated_at DESC);

CREATE TABLE IF NOT EXISTS public.voice_evaluation_calibrations (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    interaction_id          TEXT NOT NULL,
    evaluator_version       TEXT NOT NULL,
    reviewer_id             UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    metric_reviews          JSONB NOT NULL DEFAULT '[]'::jsonb,
    overall_human_decision  TEXT NULL
                                CHECK (overall_human_decision IN ('PASS', 'FAIL', 'INCONCLUSIVE', 'REVIEW_REQUIRED')),
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now())
);

CREATE INDEX IF NOT EXISTS idx_voice_eval_calibrations_company_ver
    ON public.voice_evaluation_calibrations(company_id, evaluator_version, created_at DESC);

ALTER TABLE public.voice_evaluation_calibrations ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_eval_calibrations_select ON public.voice_evaluation_calibrations;
CREATE POLICY rls_voice_eval_calibrations_select
    ON public.voice_evaluation_calibrations FOR SELECT TO authenticated
    USING (public.is_super_admin() OR public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_eval_calibrations_insert ON public.voice_evaluation_calibrations;
CREATE POLICY rls_voice_eval_calibrations_insert
    ON public.voice_evaluation_calibrations FOR INSERT TO authenticated
    WITH CHECK (public.is_super_admin() OR public.is_company_admin(company_id));

COMMIT;
