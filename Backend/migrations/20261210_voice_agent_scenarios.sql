-- ============================================================================
-- Migration: 20261210_voice_agent_scenarios.sql
-- Description: Creates public.voice_agent_scenarios to store scenario briefs,
--              simulation roles, rules, and evaluation criteria per outbound
--              campaign (modeled after Roleplay's public.scenarios table).
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.voice_agent_scenarios (
    scenario_id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id          UUID NOT NULL REFERENCES public.outbound_campaigns(id) ON DELETE CASCADE,
    title                TEXT NOT NULL,
    description          TEXT NULL,
    learner_brief        TEXT NOT NULL DEFAULT '',
    ai_role              TEXT NOT NULL DEFAULT 'AI Voice Agent',
    user_role            TEXT NOT NULL DEFAULT 'Team Member / Caller',
    ai_personality       TEXT NULL,
    simulation_rules     TEXT NOT NULL DEFAULT '',
    evaluation_criteria  JSONB NOT NULL DEFAULT '[]'::jsonb,
    difficulty           TEXT NOT NULL DEFAULT 'Medium'
                             CHECK (difficulty IN ('Easy', 'Medium', 'Hard')),
    tone                 TEXT NOT NULL DEFAULT 'Neutral',
    max_duration_minutes INTEGER NOT NULL DEFAULT 10 CHECK (max_duration_minutes > 0),
    voice_options        JSONB NOT NULL DEFAULT '[]'::jsonb,
    is_active            BOOLEAN NOT NULL DEFAULT true,
    created_by           UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at           TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at           TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_voice_agent_scenarios_campaign UNIQUE (campaign_id)
);

CREATE INDEX IF NOT EXISTS idx_voice_agent_scenarios_campaign
    ON public.voice_agent_scenarios(campaign_id, is_active);

CREATE OR REPLACE FUNCTION public.set_voice_agent_scenarios_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = timezone('utc'::text, now());
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_voice_agent_scenarios_updated_at ON public.voice_agent_scenarios;
CREATE TRIGGER trg_voice_agent_scenarios_updated_at
    BEFORE UPDATE ON public.voice_agent_scenarios
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voice_agent_scenarios_updated_at();

ALTER TABLE public.voice_agent_scenarios ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_scenarios_select ON public.voice_agent_scenarios;
CREATE POLICY rls_voice_agent_scenarios_select
    ON public.voice_agent_scenarios
    FOR SELECT
    USING (
        public.is_super_admin()
        OR EXISTS (
            SELECT 1
            FROM public.voice_agent_access vaa
            WHERE vaa.campaign_id = voice_agent_scenarios.campaign_id
              AND vaa.is_active = true
              AND public.can_access_company(vaa.company_id)
        )
    );

DROP POLICY IF EXISTS rls_voice_agent_scenarios_write ON public.voice_agent_scenarios;
CREATE POLICY rls_voice_agent_scenarios_write
    ON public.voice_agent_scenarios
    FOR ALL
    USING (public.is_super_admin())
    WITH CHECK (public.is_super_admin());

COMMIT;
