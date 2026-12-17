-- ============================================================================
-- Migration: 20261214_01_voice_survey_batches.sql
-- Description: Creates public.voiceagent_survey_batches to track department-wide,
--              manual-bulk, and Excel/CSV-uploaded Voice Survey calling batches.
-- Target Env:  Development (tdfbbeeviegrzapznyfr) ONLY.
-- Execution:   DO NOT auto-execute. Review and run manually in DEV Supabase.
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.voiceagent_survey_batches (
    id                   UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id           UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    outbound_campaign_id UUID NOT NULL REFERENCES public.outbound_campaigns(id) ON DELETE RESTRICT,
    created_by_user_id   UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    source_type          TEXT NOT NULL
                             CHECK (source_type IN ('department', 'excel_upload', 'manual_bulk')),
    department_id        UUID NULL REFERENCES public.function(function_id) ON DELETE SET NULL,
    batch_name           TEXT NOT NULL,
    original_filename    TEXT NULL,
    total_rows           INTEGER NOT NULL DEFAULT 0 CHECK (total_rows >= 0),
    valid_rows           INTEGER NOT NULL DEFAULT 0 CHECK (valid_rows >= 0),
    invalid_rows_count   INTEGER NOT NULL DEFAULT 0 CHECK (invalid_rows_count >= 0),
    invalid_rows         JSONB NOT NULL DEFAULT '[]'::jsonb,
    status               TEXT NOT NULL DEFAULT 'pending'
                             CHECK (status IN ('pending', 'submitted', 'partially_failed', 'completed', 'failed')),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT chk_voiceagent_survey_batches_row_counts
        CHECK (valid_rows + invalid_rows_count <= total_rows)
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_voiceagent_survey_batches_company_created
    ON public.voiceagent_survey_batches(company_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_voiceagent_survey_batches_campaign
    ON public.voiceagent_survey_batches(outbound_campaign_id);

CREATE INDEX IF NOT EXISTS idx_voiceagent_survey_batches_creator
    ON public.voiceagent_survey_batches(created_by_user_id, created_at DESC)
    WHERE created_by_user_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_survey_batches_department
    ON public.voiceagent_survey_batches(company_id, department_id)
    WHERE department_id IS NOT NULL;

-- Updated-at trigger
CREATE OR REPLACE FUNCTION public.set_voiceagent_survey_batches_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_voiceagent_survey_batches_updated_at ON public.voiceagent_survey_batches;
CREATE TRIGGER trg_voiceagent_survey_batches_updated_at
    BEFORE UPDATE ON public.voiceagent_survey_batches
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voiceagent_survey_batches_updated_at();

-- Relationship & immutable ownership guard trigger
CREATE OR REPLACE FUNCTION public.validate_voiceagent_survey_batch_integrity()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
DECLARE
    v_dept_company_id UUID;
    v_creator_company_id UUID;
BEGIN
    -- Validate department belongs to batch company (or is a global template with NULL company_id)
    IF NEW.department_id IS NOT NULL THEN
        SELECT f.company_id INTO v_dept_company_id
        FROM public.function f
        WHERE f.function_id = NEW.department_id;

        IF v_dept_company_id IS NOT NULL AND v_dept_company_id <> NEW.company_id THEN
            RAISE EXCEPTION 'department_id % does not belong to company_id %', NEW.department_id, NEW.company_id;
        END IF;
    END IF;

    -- Validate creator belongs to batch company (when creator is set)
    IF NEW.created_by_user_id IS NOT NULL THEN
        SELECT u.company_id INTO v_creator_company_id
        FROM public.users u
        WHERE u.user_id = NEW.created_by_user_id;

        IF v_creator_company_id IS NOT NULL AND v_creator_company_id <> NEW.company_id
           AND NOT public.is_super_admin() THEN
            RAISE EXCEPTION 'created_by_user_id % does not belong to company_id %', NEW.created_by_user_id, NEW.company_id;
        END IF;
    END IF;

    -- Prevent ordinary managers from altering immutable ownership/source fields on UPDATE
    IF TG_OP = 'UPDATE' AND public.current_app_user_id() IS NOT NULL
       AND NOT public.is_super_admin()
       AND NOT public.is_company_admin(OLD.company_id) THEN
        IF NEW.company_id IS DISTINCT FROM OLD.company_id
           OR NEW.outbound_campaign_id IS DISTINCT FROM OLD.outbound_campaign_id
           OR NEW.created_by_user_id IS DISTINCT FROM OLD.created_by_user_id
           OR NEW.source_type IS DISTINCT FROM OLD.source_type THEN
            RAISE EXCEPTION 'Immutable batch ownership fields cannot be modified by non-admin users';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_validate_voiceagent_survey_batch_integrity ON public.voiceagent_survey_batches;
CREATE TRIGGER trg_validate_voiceagent_survey_batch_integrity
    BEFORE INSERT OR UPDATE ON public.voiceagent_survey_batches
    FOR EACH ROW
    EXECUTE FUNCTION public.validate_voiceagent_survey_batch_integrity();

-- Row-Level Security
ALTER TABLE public.voiceagent_survey_batches ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voiceagent_survey_batches_select ON public.voiceagent_survey_batches;
CREATE POLICY rls_voiceagent_survey_batches_select
    ON public.voiceagent_survey_batches
    FOR SELECT
    TO authenticated
    USING (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR (
            public.can_access_company(company_id)
            AND created_by_user_id = public.current_app_user_id()
        )
    );

DROP POLICY IF EXISTS rls_voiceagent_survey_batches_insert ON public.voiceagent_survey_batches;
CREATE POLICY rls_voiceagent_survey_batches_insert
    ON public.voiceagent_survey_batches
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR (
            public.can_access_company(company_id)
            AND created_by_user_id = public.current_app_user_id()
        )
    );

DROP POLICY IF EXISTS rls_voiceagent_survey_batches_update ON public.voiceagent_survey_batches;
CREATE POLICY rls_voiceagent_survey_batches_update
    ON public.voiceagent_survey_batches
    FOR UPDATE
    TO authenticated
    USING (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR (
            public.can_access_company(company_id)
            AND created_by_user_id = public.current_app_user_id()
        )
    )
    WITH CHECK (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR (
            public.can_access_company(company_id)
            AND created_by_user_id = public.current_app_user_id()
        )
    );

NOTIFY pgrst, 'reload schema';

COMMIT;
