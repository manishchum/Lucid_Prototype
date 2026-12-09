-- ============================================================================
-- Migration: 20261208_voice_outbound_agents_and_campaigns.sql
-- Description: Consolidated, idempotent schema setup for Lucid Outbound Voice
--              Agents and Outbound Campaigns (Sarvam integration).
--              Safe to run on a fresh database OR on a database where an
--              earlier version of outbound_agents / outbound_campaigns exists.
-- Target Env:  Development (tdfbbeeviegrzapznyfr) first, then Production
--              (fmkikkebrxyzjsffqgex) after review.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

-- ============================================================================
-- 1. OUTBOUND AGENTS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.outbound_agents (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    provider                TEXT NOT NULL DEFAULT 'sarvam'
                                CHECK (provider IN ('sarvam', 'elevenlabs', 'openai', 'vapi', 'retell', 'custom')),
    external_agent_id       TEXT NOT NULL,
    external_agent_name     TEXT NOT NULL,
    external_version        INTEGER NULL,
    agent_status            TEXT NOT NULL DEFAULT 'unknown',
    channel_type            TEXT NOT NULL DEFAULT 'v2v',
    agent_config            JSONB NOT NULL DEFAULT '{}'::jsonb,
    agent_metadata          JSONB NOT NULL DEFAULT '{}'::jsonb,
    raw_sarvam_response     JSONB NOT NULL DEFAULT '{}'::jsonb,
    agent_classification    TEXT NOT NULL DEFAULT 'draft_testing'
                                CHECK (agent_classification IN ('draft_testing', 'committed', 'deployed', 'campaign_associated')),
    available_versions      JSONB NOT NULL DEFAULT '[]'::jsonb,
    deployment_associations JSONB NOT NULL DEFAULT '[]'::jsonb,
    campaign_associations   JSONB NOT NULL DEFAULT '[]'::jsonb,
    discovery_source        TEXT NOT NULL DEFAULT 'sarvam_rest',
    is_active               BOOLEAN NOT NULL DEFAULT true,
    last_synced_at          TIMESTAMPTZ NULL,
    created_by              UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_outbound_agents_company_provider_ext UNIQUE (company_id, provider, external_agent_id)
);

-- Ensure additive columns & hardened status constraint exist if table was created earlier
ALTER TABLE public.outbound_agents
    ADD COLUMN IF NOT EXISTS agent_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS raw_sarvam_response JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS agent_classification TEXT NOT NULL DEFAULT 'draft_testing'
        CHECK (agent_classification IN ('draft_testing', 'committed', 'deployed', 'campaign_associated')),
    ADD COLUMN IF NOT EXISTS available_versions JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS deployment_associations JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS campaign_associations JSONB NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS discovery_source TEXT NOT NULL DEFAULT 'sarvam_rest';

ALTER TABLE public.outbound_agents
    DROP CONSTRAINT IF EXISTS outbound_agents_agent_status_check;

-- Normalize any unexpected legacy statuses to 'unknown' before applying CHECK constraint
UPDATE public.outbound_agents
SET agent_status = 'unknown'
WHERE agent_status IS NULL
   OR lower(trim(agent_status)) NOT IN ('active', 'draft', 'paused', 'archived', 'committed', 'unknown');

ALTER TABLE public.outbound_agents
    ADD CONSTRAINT outbound_agents_agent_status_check
        CHECK (agent_status IN ('active', 'draft', 'paused', 'archived', 'committed', 'unknown'));

ALTER TABLE public.outbound_agents
    ALTER COLUMN agent_status SET DEFAULT 'unknown';

-- Indexes
CREATE INDEX IF NOT EXISTS idx_outbound_agents_company_active
    ON public.outbound_agents(company_id, is_active);

CREATE INDEX IF NOT EXISTS idx_outbound_agents_external_id
    ON public.outbound_agents(external_agent_id);

CREATE INDEX IF NOT EXISTS idx_outbound_agents_company_provider_ext
    ON public.outbound_agents(company_id, provider, external_agent_id);

CREATE INDEX IF NOT EXISTS idx_outbound_agents_company_classification
    ON public.outbound_agents(company_id, agent_classification);

-- Updated-at trigger
CREATE OR REPLACE FUNCTION public.set_outbound_agents_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = timezone('utc'::text, now());
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_outbound_agents_updated_at ON public.outbound_agents;
CREATE TRIGGER trg_outbound_agents_updated_at
    BEFORE UPDATE ON public.outbound_agents
    FOR EACH ROW
    EXECUTE FUNCTION public.set_outbound_agents_updated_at();

-- RLS
ALTER TABLE public.outbound_agents ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_outbound_agents_select ON public.outbound_agents;
CREATE POLICY rls_outbound_agents_select
    ON public.outbound_agents
    FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_outbound_agents_insert ON public.outbound_agents;
CREATE POLICY rls_outbound_agents_insert
    ON public.outbound_agents
    FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_outbound_agents_update ON public.outbound_agents;
CREATE POLICY rls_outbound_agents_update
    ON public.outbound_agents
    FOR UPDATE
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_outbound_agents_delete ON public.outbound_agents;
CREATE POLICY rls_outbound_agents_delete
    ON public.outbound_agents
    FOR DELETE
    USING (public.is_company_admin(company_id) OR public.is_super_admin());

-- ============================================================================
-- 2. OUTBOUND CAMPAIGNS TABLE
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.outbound_campaigns (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id          UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    provider            TEXT NOT NULL DEFAULT 'sarvam'
                            CHECK (provider IN ('sarvam', 'elevenlabs', 'openai', 'vapi', 'retell', 'custom')),
    sarvam_campaign_id  TEXT NOT NULL,
    campaign_name       TEXT NOT NULL,
    description         TEXT NULL,
    campaign_status     TEXT NOT NULL DEFAULT 'unknown',
    sarvam_agent_id     TEXT NULL,
    sarvam_app_version  INTEGER NULL,
    outbound_agent_id   UUID NULL REFERENCES public.outbound_agents(id) ON DELETE SET NULL,
    timezone            TEXT NULL,
    starts_at           TIMESTAMPTZ NULL,
    ends_at             TIMESTAMPTZ NULL,
    schedule_config     JSONB NOT NULL DEFAULT '{}'::jsonb,
    campaign_metadata   JSONB NOT NULL DEFAULT '{}'::jsonb,
    raw_sarvam_response JSONB NOT NULL DEFAULT '{}'::jsonb,
    is_active           BOOLEAN NOT NULL DEFAULT true,
    last_synced_at      TIMESTAMPTZ NULL,
    created_by          UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_outbound_campaigns_company_provider_ext UNIQUE (company_id, provider, sarvam_campaign_id)
);

-- Ensure additive columns exist if table was created earlier
ALTER TABLE public.outbound_campaigns
    ADD COLUMN IF NOT EXISTS timezone TEXT NULL,
    ADD COLUMN IF NOT EXISTS starts_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS ends_at TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS raw_sarvam_response JSONB NOT NULL DEFAULT '{}'::jsonb;

-- Indexes
CREATE INDEX IF NOT EXISTS idx_outbound_campaigns_company_active
    ON public.outbound_campaigns(company_id, is_active);

CREATE INDEX IF NOT EXISTS idx_outbound_campaigns_company_status
    ON public.outbound_campaigns(company_id, campaign_status);

CREATE INDEX IF NOT EXISTS idx_outbound_campaigns_agent_fk
    ON public.outbound_campaigns(outbound_agent_id);

CREATE INDEX IF NOT EXISTS idx_outbound_campaigns_sarvam_agent
    ON public.outbound_campaigns(sarvam_agent_id);

CREATE INDEX IF NOT EXISTS idx_outbound_campaigns_company_provider_ext
    ON public.outbound_campaigns(company_id, provider, sarvam_campaign_id);

-- Updated-at trigger
CREATE OR REPLACE FUNCTION public.set_outbound_campaigns_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = timezone('utc'::text, now());
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_outbound_campaigns_updated_at ON public.outbound_campaigns;
CREATE TRIGGER trg_outbound_campaigns_updated_at
    BEFORE UPDATE ON public.outbound_campaigns
    FOR EACH ROW
    EXECUTE FUNCTION public.set_outbound_campaigns_updated_at();

-- RLS
ALTER TABLE public.outbound_campaigns ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_outbound_campaigns_select ON public.outbound_campaigns;
CREATE POLICY rls_outbound_campaigns_select
    ON public.outbound_campaigns
    FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_outbound_campaigns_insert ON public.outbound_campaigns;
CREATE POLICY rls_outbound_campaigns_insert
    ON public.outbound_campaigns
    FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_outbound_campaigns_update ON public.outbound_campaigns;
CREATE POLICY rls_outbound_campaigns_update
    ON public.outbound_campaigns
    FOR UPDATE
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_outbound_campaigns_delete ON public.outbound_campaigns;
CREATE POLICY rls_outbound_campaigns_delete
    ON public.outbound_campaigns
    FOR DELETE
    USING (public.is_company_admin(company_id) OR public.is_super_admin());

-- ============================================================================
-- 3. IDEMPOTENT BACKFILL OF AGENT CLASSIFICATIONS
-- ============================================================================
UPDATE public.outbound_agents AS oa
SET agent_classification = CASE
    WHEN EXISTS (
        SELECT 1
        FROM public.outbound_campaigns AS oc
        WHERE oc.company_id = oa.company_id
          AND oc.is_active = true
          AND (oc.outbound_agent_id = oa.id OR oc.sarvam_agent_id = oa.external_agent_id)
    ) OR (
        jsonb_typeof(oa.campaign_associations) = 'array'
        AND jsonb_array_length(oa.campaign_associations) > 0
    ) THEN 'campaign_associated'
    WHEN lower(COALESCE(oa.agent_config->>'is_deployed', '')) IN ('true', 't', '1', 'yes')
      OR (
          jsonb_typeof(oa.deployment_associations) = 'array'
          AND jsonb_array_length(oa.deployment_associations) > 0
      ) THEN 'deployed'
    WHEN (
        jsonb_typeof(oa.available_versions) = 'array'
        AND EXISTS (
            SELECT 1
            FROM jsonb_array_elements(oa.available_versions) AS v
            WHERE jsonb_typeof(v) = 'object'
              AND lower(COALESCE(v->>'status', '')) = 'committed'
        )
    ) OR lower(COALESCE(oa.agent_config->>'sarvam_status', '')) = 'committed' THEN 'committed'
    ELSE 'draft_testing'
END;

NOTIFY pgrst, 'reload schema';

COMMIT;
