-- ============================================================================
-- Migration: 20261208_voice_agent_builder_tables.sql
-- Description: Phase 2 Database Foundation for Lucid Sarvam Voice Agent Builder.
--              Reuses public.outbound_agents, public.outbound_campaigns,
--              public.companies, public.users, and vault.secrets.
--              Adds:
--                1. public.voice_agent_versions
--                2. public.voice_agent_tools
--                3. public.voice_agent_deployments
--                4. public.voice_agent_test_calls
--                5. public.voice_agent_sync_logs
-- Prerequisite: Run 20261208_voice_outbound_agents_and_campaigns.sql first.
-- Target Env:   Development (tdfbbeeviegrzapznyfr) first, then Production
--               (fmkikkebrxyzjsffqgex) after review.
-- Execution:    DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

-- Ensure supabase_vault is available without failing on managed-role privileges
DO $$
BEGIN
    CREATE EXTENSION IF NOT EXISTS "supabase_vault" CASCADE;
EXCEPTION
    WHEN insufficient_privilege THEN
        NULL;
END $$;

-- Shared updated_at trigger function for builder tables
CREATE OR REPLACE FUNCTION public.set_voice_builder_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = timezone('utc'::text, now());
    RETURN NEW;
END;
$$;

-- ============================================================================
-- 1. VOICE AGENT VERSIONS (Immutable committed config snapshots)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_agent_versions (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id          UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    agent_id            UUID NOT NULL REFERENCES public.outbound_agents(id) ON DELETE CASCADE,
    config_version      INTEGER NOT NULL CHECK (config_version >= 1),
    config_json         JSONB NOT NULL DEFAULT '{}'::jsonb,
    sarvam_agent_id     TEXT NULL,
    sarvam_version_id   INTEGER NULL,
    status              TEXT NOT NULL DEFAULT 'draft'
                            CHECK (status IN ('draft', 'committed', 'archived', 'failed')),
    sync_status         TEXT NOT NULL DEFAULT 'pending'
                            CHECK (sync_status IN ('pending', 'synced', 'failed', 'out_of_sync')),
    change_summary      TEXT NULL,
    created_by          UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_voice_agent_versions_agent_cfg_ver UNIQUE (agent_id, config_version)
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_agent_versions_sarvam_ver
    ON public.voice_agent_versions(agent_id, sarvam_version_id)
    WHERE sarvam_version_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_agent_versions_company_agent
    ON public.voice_agent_versions(company_id, agent_id, config_version DESC);

CREATE INDEX IF NOT EXISTS idx_voice_agent_versions_status
    ON public.voice_agent_versions(company_id, status);

-- Prevent overwriting or reverting committed configuration snapshots
CREATE OR REPLACE FUNCTION public.prevent_committed_voice_version_overwrite()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    IF OLD.status = 'committed' THEN
        IF NEW.status NOT IN ('committed', 'archived') THEN
            RAISE EXCEPTION 'Committed voice_agent_versions cannot revert to status %.', NEW.status
                USING ERRCODE = '22000';
        END IF;
        IF NEW.config_json IS DISTINCT FROM OLD.config_json
           OR NEW.config_version IS DISTINCT FROM OLD.config_version
           OR NEW.agent_id IS DISTINCT FROM OLD.agent_id
           OR NEW.company_id IS DISTINCT FROM OLD.company_id
           OR (OLD.sarvam_agent_id IS NOT NULL AND NEW.sarvam_agent_id IS DISTINCT FROM OLD.sarvam_agent_id)
           OR (OLD.sarvam_version_id IS NOT NULL AND NEW.sarvam_version_id IS DISTINCT FROM OLD.sarvam_version_id) THEN
            RAISE EXCEPTION 'Committed voice_agent_versions snapshots are immutable; create a new version instead.'
                USING ERRCODE = '22000';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_voice_agent_versions_immutable ON public.voice_agent_versions;
CREATE TRIGGER trg_voice_agent_versions_immutable
    BEFORE UPDATE ON public.voice_agent_versions
    FOR EACH ROW
    EXECUTE FUNCTION public.prevent_committed_voice_version_overwrite();

DROP TRIGGER IF EXISTS trg_voice_agent_versions_updated_at ON public.voice_agent_versions;
CREATE TRIGGER trg_voice_agent_versions_updated_at
    BEFORE UPDATE ON public.voice_agent_versions
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voice_builder_updated_at();

ALTER TABLE public.voice_agent_versions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_versions_select ON public.voice_agent_versions;
CREATE POLICY rls_voice_agent_versions_select
    ON public.voice_agent_versions FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_agent_versions_insert ON public.voice_agent_versions;
CREATE POLICY rls_voice_agent_versions_insert
    ON public.voice_agent_versions FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_versions_update ON public.voice_agent_versions;
CREATE POLICY rls_voice_agent_versions_update
    ON public.voice_agent_versions FOR UPDATE
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_versions_delete ON public.voice_agent_versions;
CREATE POLICY rls_voice_agent_versions_delete
    ON public.voice_agent_versions FOR DELETE
    USING (public.is_company_admin(company_id) OR public.is_super_admin());

-- ============================================================================
-- 2. VOICE AGENT TOOLS (Configurable HTTP & built-in tools + Vault refs)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_agent_tools (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    agent_id                UUID NOT NULL REFERENCES public.outbound_agents(id) ON DELETE CASCADE,
    tool_name               TEXT NOT NULL,
    tool_type               TEXT NOT NULL DEFAULT 'http'
                                CHECK (tool_type IN ('http', 'sarvam_builtin', 'kb_query', 'call_transfer')),
    tool_config             JSONB NOT NULL DEFAULT '{}'::jsonb,
    credential_secret_id    UUID NULL REFERENCES vault.secrets(id) ON DELETE SET NULL,
    sarvam_tool_id          TEXT NULL,
    is_active               BOOLEAN NOT NULL DEFAULT true,
    created_by              UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT uq_voice_agent_tools_agent_name UNIQUE (agent_id, tool_name)
);

CREATE INDEX IF NOT EXISTS idx_voice_agent_tools_company_agent
    ON public.voice_agent_tools(company_id, agent_id, is_active);

DROP TRIGGER IF EXISTS trg_voice_agent_tools_updated_at ON public.voice_agent_tools;
CREATE TRIGGER trg_voice_agent_tools_updated_at
    BEFORE UPDATE ON public.voice_agent_tools
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voice_builder_updated_at();

ALTER TABLE public.voice_agent_tools ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_tools_select ON public.voice_agent_tools;
CREATE POLICY rls_voice_agent_tools_select
    ON public.voice_agent_tools FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_agent_tools_insert ON public.voice_agent_tools;
CREATE POLICY rls_voice_agent_tools_insert
    ON public.voice_agent_tools FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_tools_update ON public.voice_agent_tools;
CREATE POLICY rls_voice_agent_tools_update
    ON public.voice_agent_tools FOR UPDATE
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_tools_delete ON public.voice_agent_tools;
CREATE POLICY rls_voice_agent_tools_delete
    ON public.voice_agent_tools FOR DELETE
    USING (public.is_company_admin(company_id) OR public.is_super_admin());

-- ============================================================================
-- 3. VOICE AGENT DEPLOYMENTS (Inbound deployments & outbound campaign links)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_agent_deployments (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    agent_id                UUID NOT NULL REFERENCES public.outbound_agents(id) ON DELETE CASCADE,
    agent_version_id        UUID NULL REFERENCES public.voice_agent_versions(id) ON DELETE SET NULL,
    campaign_id             UUID NULL REFERENCES public.outbound_campaigns(id) ON DELETE SET NULL,
    sarvam_deployment_id    TEXT NULL,
    sarvam_agent_id         TEXT NULL,
    sarvam_version_id       INTEGER NULL,
    deployment_type         TEXT NOT NULL CHECK (deployment_type IN ('inbound', 'outbound')),
    deployment_name         TEXT NOT NULL,
    status                  TEXT NOT NULL DEFAULT 'draft'
                                CHECK (status IN ('draft', 'active', 'paused', 'ended', 'cancelled', 'failed')),
    sync_status             TEXT NOT NULL DEFAULT 'pending'
                                CHECK (sync_status IN ('pending', 'synced', 'failed')),
    channel_config          JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by              UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now())
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_agent_deployments_sarvam_id
    ON public.voice_agent_deployments(company_id, sarvam_deployment_id)
    WHERE sarvam_deployment_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_agent_deployments_company_type_status
    ON public.voice_agent_deployments(company_id, deployment_type, status);

CREATE INDEX IF NOT EXISTS idx_voice_agent_deployments_agent
    ON public.voice_agent_deployments(agent_id);

DROP TRIGGER IF EXISTS trg_voice_agent_deployments_updated_at ON public.voice_agent_deployments;
CREATE TRIGGER trg_voice_agent_deployments_updated_at
    BEFORE UPDATE ON public.voice_agent_deployments
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voice_builder_updated_at();

ALTER TABLE public.voice_agent_deployments ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_deployments_select ON public.voice_agent_deployments;
CREATE POLICY rls_voice_agent_deployments_select
    ON public.voice_agent_deployments FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_agent_deployments_insert ON public.voice_agent_deployments;
CREATE POLICY rls_voice_agent_deployments_insert
    ON public.voice_agent_deployments FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_deployments_update ON public.voice_agent_deployments;
CREATE POLICY rls_voice_agent_deployments_update
    ON public.voice_agent_deployments FOR UPDATE
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_deployments_delete ON public.voice_agent_deployments;
CREATE POLICY rls_voice_agent_deployments_delete
    ON public.voice_agent_deployments FOR DELETE
    USING (public.is_company_admin(company_id) OR public.is_super_admin());

-- ============================================================================
-- 4. VOICE AGENT TEST CALLS (Simulated & controlled phone test history)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_agent_test_calls (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id              UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    agent_id                UUID NOT NULL REFERENCES public.outbound_agents(id) ON DELETE CASCADE,
    agent_version_id        UUID NULL REFERENCES public.voice_agent_versions(id) ON DELETE SET NULL,
    test_type               TEXT NOT NULL DEFAULT 'simulated'
                                CHECK (test_type IN ('simulated', 'phone')),
    sarvam_attempt_id       TEXT NULL,
    sarvam_run_id           TEXT NULL,
    test_phone_reference    TEXT NULL,
    status                  TEXT NOT NULL DEFAULT 'initiated'
                                CHECK (status IN ('initiated', 'running', 'completed', 'failed', 'cancelled')),
    result                  JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by              UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now())
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_agent_test_calls_attempt
    ON public.voice_agent_test_calls(company_id, sarvam_attempt_id)
    WHERE sarvam_attempt_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voice_agent_test_calls_company_agent
    ON public.voice_agent_test_calls(company_id, agent_id, created_at DESC);

DROP TRIGGER IF EXISTS trg_voice_agent_test_calls_updated_at ON public.voice_agent_test_calls;
CREATE TRIGGER trg_voice_agent_test_calls_updated_at
    BEFORE UPDATE ON public.voice_agent_test_calls
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voice_builder_updated_at();

ALTER TABLE public.voice_agent_test_calls ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_test_calls_select ON public.voice_agent_test_calls;
CREATE POLICY rls_voice_agent_test_calls_select
    ON public.voice_agent_test_calls FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_agent_test_calls_insert ON public.voice_agent_test_calls;
CREATE POLICY rls_voice_agent_test_calls_insert
    ON public.voice_agent_test_calls FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_test_calls_update ON public.voice_agent_test_calls;
CREATE POLICY rls_voice_agent_test_calls_update
    ON public.voice_agent_test_calls FOR UPDATE
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

DROP POLICY IF EXISTS rls_voice_agent_test_calls_delete ON public.voice_agent_test_calls;
CREATE POLICY rls_voice_agent_test_calls_delete
    ON public.voice_agent_test_calls FOR DELETE
    USING (public.is_company_admin(company_id) OR public.is_super_admin());

-- ============================================================================
-- 5. VOICE AGENT SYNC LOGS (MCP & REST operation audit / idempotency trace)
-- ============================================================================
CREATE TABLE IF NOT EXISTS public.voice_agent_sync_logs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id          UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    agent_id            UUID NULL REFERENCES public.outbound_agents(id) ON DELETE SET NULL,
    agent_version_id    UUID NULL REFERENCES public.voice_agent_versions(id) ON DELETE SET NULL,
    operation           TEXT NOT NULL,
    provider            TEXT NOT NULL DEFAULT 'sarvam',
    transport           TEXT NOT NULL CHECK (transport IN ('mcp', 'rest')),
    request_id          TEXT NULL,
    status              TEXT NOT NULL CHECK (status IN ('pending', 'success', 'failed')),
    error_code          TEXT NULL,
    error_message       TEXT NULL,
    metadata            JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by          UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now())
);

CREATE INDEX IF NOT EXISTS idx_voice_agent_sync_logs_company_created
    ON public.voice_agent_sync_logs(company_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_voice_agent_sync_logs_agent
    ON public.voice_agent_sync_logs(agent_id, created_at DESC);

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_agent_sync_logs_request
    ON public.voice_agent_sync_logs(company_id, operation, request_id)
    WHERE request_id IS NOT NULL;

ALTER TABLE public.voice_agent_sync_logs ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_sync_logs_select ON public.voice_agent_sync_logs;
CREATE POLICY rls_voice_agent_sync_logs_select
    ON public.voice_agent_sync_logs FOR SELECT
    USING (public.can_access_company(company_id));

DROP POLICY IF EXISTS rls_voice_agent_sync_logs_insert ON public.voice_agent_sync_logs;
CREATE POLICY rls_voice_agent_sync_logs_insert
    ON public.voice_agent_sync_logs FOR INSERT
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

NOTIFY pgrst, 'reload schema';

COMMIT;
