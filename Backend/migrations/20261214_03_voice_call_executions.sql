-- ============================================================================
-- Migration: 20261214_03_voice_call_executions.sql
-- Description: Creates public.voiceagent_call_executions for unified individual,
--              department-wise, and Excel-uploaded call attempts, retries,
--              transcripts, output_agent_variables (JSONB), and recordings.
-- Target Env:  Development (tdfbbeeviegrzapznyfr) ONLY.
-- Execution:   DO NOT auto-execute. Review and run manually in DEV Supabase.
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.voiceagent_call_executions (
    id                       UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id               UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    outbound_campaign_id     UUID NULL REFERENCES public.outbound_campaigns(id) ON DELETE SET NULL,
    sarvam_campaign_id       TEXT NULL,
    batch_id                 UUID NULL REFERENCES public.voiceagent_survey_batches(id) ON DELETE SET NULL,
    employee_user_id         UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    department_id            UUID NULL REFERENCES public.function(function_id) ON DELETE SET NULL,
    department_name_snapshot TEXT NULL,
    initiated_by_user_id     UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    recipient_name           TEXT NULL,
    recipient_phone          TEXT NOT NULL,
    user_identifier          TEXT NOT NULL,
    cohort_id                TEXT NULL,
    attempt_id               TEXT NULL,
    interaction_id           TEXT NULL,
    retry_attempt            INTEGER NOT NULL DEFAULT 0 CHECK (retry_attempt >= 0),
    parent_execution_id      UUID NULL REFERENCES public.voiceagent_call_executions(id) ON DELETE SET NULL,
    is_latest_attempt        BOOLEAN NOT NULL DEFAULT true,
    call_mode                TEXT NOT NULL
                                 CHECK (call_mode IN ('campaign_cohort', 'instant_outbound')),
    connectivity_status      TEXT NULL
                                 CHECK (connectivity_status IN ('connected', 'busy', 'no_answer', 'failed')),
    completion_status        TEXT NOT NULL DEFAULT 'queued'
                                 CHECK (completion_status IN ('queued', 'completed', 'partial', 'failed')),
    next_action_status       TEXT NULL,
    failure_reason           TEXT NULL,
    duration_seconds         NUMERIC NULL CHECK (duration_seconds IS NULL OR duration_seconds >= 0),
    executed_at              TIMESTAMPTZ NULL,
    start_datetime           TIMESTAMPTZ NULL,
    end_datetime             TIMESTAMPTZ NULL,
    interaction_transcript   JSONB NULL,
    initial_agent_variables  JSONB NULL,
    final_agent_variables    JSONB NULL,
    output_agent_variables   JSONB NULL,
    recording_url            TEXT NULL,
    recording_storage_path   TEXT NULL,
    webhook_event_id         UUID NULL REFERENCES public.voiceagent_webhook_events(id) ON DELETE SET NULL,
    created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_voiceagent_call_executions_user_identifier_retry UNIQUE (user_identifier, retry_attempt),
    CONSTRAINT chk_voiceagent_call_executions_no_self_parent
        CHECK (parent_execution_id IS NULL OR parent_execution_id <> id),
    CONSTRAINT chk_voiceagent_call_executions_retry_parent
        CHECK (
            (retry_attempt = 0 AND parent_execution_id IS NULL)
            OR (retry_attempt > 0 AND parent_execution_id IS NOT NULL)
        )
);

-- Enforce at most ONE latest-attempt row per logical call (user_identifier)
CREATE UNIQUE INDEX IF NOT EXISTS uq_voiceagent_call_executions_latest_per_call
    ON public.voiceagent_call_executions(user_identifier)
    WHERE is_latest_attempt = true;

-- Unique upstream identifiers where present
CREATE UNIQUE INDEX IF NOT EXISTS uq_voiceagent_call_executions_attempt_id
    ON public.voiceagent_call_executions(attempt_id)
    WHERE attempt_id IS NOT NULL;

CREATE UNIQUE INDEX IF NOT EXISTS uq_voiceagent_call_executions_interaction_id
    ON public.voiceagent_call_executions(interaction_id)
    WHERE interaction_id IS NOT NULL;

-- Query & analytics indexes
CREATE INDEX IF NOT EXISTS idx_voiceagent_call_executions_company_latest
    ON public.voiceagent_call_executions(company_id, is_latest_attempt, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_voiceagent_call_executions_company_dept_latest
    ON public.voiceagent_call_executions(company_id, department_id, is_latest_attempt, created_at DESC)
    WHERE department_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_call_executions_employee_created
    ON public.voiceagent_call_executions(employee_user_id, created_at DESC)
    WHERE employee_user_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_call_executions_batch
    ON public.voiceagent_call_executions(batch_id)
    WHERE batch_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_call_executions_parent
    ON public.voiceagent_call_executions(parent_execution_id)
    WHERE parent_execution_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_call_executions_cohort_phone
    ON public.voiceagent_call_executions(cohort_id, recipient_phone)
    WHERE cohort_id IS NOT NULL;

-- Updated-at + immutable historical department snapshot trigger
CREATE OR REPLACE FUNCTION public.set_voiceagent_call_executions_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = now();

    IF TG_OP = 'UPDATE' THEN
        -- Preserve historical department snapshot against accidental overwrites
        -- while still allowing FK ON DELETE SET NULL on department_id.
        IF OLD.department_id IS NOT NULL AND NEW.department_id IS NOT NULL
           AND NEW.department_id IS DISTINCT FROM OLD.department_id THEN
            RAISE EXCEPTION 'Historical department_id snapshot is immutable';
        END IF;

        IF OLD.department_name_snapshot IS NOT NULL
           AND NEW.department_name_snapshot IS DISTINCT FROM OLD.department_name_snapshot THEN
            RAISE EXCEPTION 'Historical department_name_snapshot is immutable';
        END IF;
    END IF;

    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_voiceagent_call_executions_updated_at ON public.voiceagent_call_executions;
CREATE TRIGGER trg_voiceagent_call_executions_updated_at
    BEFORE UPDATE ON public.voiceagent_call_executions
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voiceagent_call_executions_updated_at();

-- Row-Level Security
-- NOTE: Authenticated UPDATE and DELETE policies are intentionally omitted;
-- telemetry/retry/outcome updates are performed exclusively by service_role workers.
ALTER TABLE public.voiceagent_call_executions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voiceagent_call_executions_select ON public.voiceagent_call_executions;
CREATE POLICY rls_voiceagent_call_executions_select
    ON public.voiceagent_call_executions
    FOR SELECT
    TO authenticated
    USING (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR employee_user_id = public.current_app_user_id()
        OR (
            public.can_access_company(company_id)
            AND (
                initiated_by_user_id = public.current_app_user_id()
                OR EXISTS (
                    SELECT 1
                    FROM public.users u
                    WHERE u.user_id = voiceagent_call_executions.employee_user_id
                      AND u.company_id = voiceagent_call_executions.company_id
                      AND u.manager_id = public.current_app_user_id()
                )
                OR (
                    voiceagent_call_executions.department_id IS NOT NULL
                    AND EXISTS (
                        SELECT 1
                        FROM public.function f
                        WHERE f.function_id = voiceagent_call_executions.department_id
                          AND (f.company_id = voiceagent_call_executions.company_id OR f.company_id IS NULL)
                    )
                    AND EXISTS (
                        SELECT 1
                        FROM public.user_role_assignments ura
                        JOIN public.roles r ON r.role_id = ura.role_id
                        WHERE ura.user_id = public.current_app_user_id()
                          AND ura.is_active = true
                          AND (ura.expires_at IS NULL OR ura.expires_at > now())
                          AND ura.scope_type = 'DEPARTMENT'
                          AND ura.scope_id = voiceagent_call_executions.department_id
                          AND r.name IN ('MANAGER', 'ADMIN', 'CEO')
                    )
                )
            )
        )
    );

DROP POLICY IF EXISTS rls_voiceagent_call_executions_insert ON public.voiceagent_call_executions;
CREATE POLICY rls_voiceagent_call_executions_insert
    ON public.voiceagent_call_executions
    FOR INSERT
    TO authenticated
    WITH CHECK (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR (
            public.can_access_company(company_id)
            AND initiated_by_user_id = public.current_app_user_id()
        )
    );

NOTIFY pgrst, 'reload schema';

COMMIT;
