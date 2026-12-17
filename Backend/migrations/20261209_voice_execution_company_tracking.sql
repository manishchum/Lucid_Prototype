-- ============================================================================
-- Migration: 20261209_voice_execution_company_tracking.sql
-- Description: Extends existing public.voice_agent_sync_logs to persist
--              company_id, campaign_id, cohort_id, and interaction_id across
--              outbound campaign executions and Sarvam webhook callbacks for
--              company-segregated call logs and analytics.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

ALTER TABLE public.voice_agent_sync_logs
    ADD COLUMN IF NOT EXISTS campaign_id UUID NULL REFERENCES public.outbound_campaigns(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS cohort_id TEXT NULL,
    ADD COLUMN IF NOT EXISTS interaction_id TEXT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_sync_logs_company_campaign
    ON public.voice_agent_sync_logs(company_id, campaign_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_voice_sync_logs_cohort_id
    ON public.voice_agent_sync_logs(cohort_id)
    WHERE cohort_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_sync_logs_interaction_id
    ON public.voice_agent_sync_logs(interaction_id)
    WHERE interaction_id IS NOT NULL;

COMMIT;
