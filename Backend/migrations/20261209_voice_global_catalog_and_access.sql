-- ============================================================================
-- Migration: 20261209_voice_global_catalog_and_access.sql
-- Description: Extends public.outbound_campaigns for global catalog support
--              and creates public.voice_agent_access for company/employee
--              campaign access control.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

-- 1. Global catalog columns on public.outbound_campaigns
ALTER TABLE public.outbound_campaigns
    ALTER COLUMN company_id DROP NOT NULL;

ALTER TABLE public.outbound_campaigns
    ADD COLUMN IF NOT EXISTS is_global BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS catalog_status TEXT NOT NULL DEFAULT 'active';

-- 2. public.voice_agent_access
CREATE TABLE IF NOT EXISTS public.voice_agent_access (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    company_id  UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    campaign_id UUID NOT NULL REFERENCES public.outbound_campaigns(id) ON DELETE CASCADE,
    user_id     UUID NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    access_type TEXT NOT NULL CHECK (access_type IN ('company', 'employee')),
    is_active   BOOLEAN NOT NULL DEFAULT true,
    granted_by  UUID NULL REFERENCES public.users(user_id) ON DELETE SET NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT timezone('utc'::text, now()),
    CONSTRAINT chk_voice_agent_access_type_user CHECK (
        (access_type = 'company' AND user_id IS NULL)
        OR (access_type = 'employee' AND user_id IS NOT NULL)
    )
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_agent_access_company
    ON public.voice_agent_access(company_id, campaign_id)
    WHERE access_type = 'company';

CREATE UNIQUE INDEX IF NOT EXISTS uq_voice_agent_access_employee
    ON public.voice_agent_access(company_id, campaign_id, user_id)
    WHERE access_type = 'employee';

CREATE INDEX IF NOT EXISTS idx_voice_agent_access_company_lookup
    ON public.voice_agent_access(company_id, access_type, is_active);

CREATE INDEX IF NOT EXISTS idx_voice_agent_access_employee_lookup
    ON public.voice_agent_access(company_id, user_id, is_active)
    WHERE access_type = 'employee';

CREATE INDEX IF NOT EXISTS idx_voice_agent_access_campaign_active
    ON public.voice_agent_access(campaign_id, access_type, is_active);

CREATE INDEX IF NOT EXISTS idx_voice_agent_access_user_active
    ON public.voice_agent_access(company_id, user_id, access_type, is_active)
    WHERE user_id IS NOT NULL;

CREATE OR REPLACE FUNCTION public.set_voice_agent_access_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
SET search_path = public, pg_temp
AS $$
BEGIN
    NEW.updated_at = timezone('utc'::text, now());
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_voice_agent_access_updated_at ON public.voice_agent_access;
CREATE TRIGGER trg_voice_agent_access_updated_at
    BEFORE UPDATE ON public.voice_agent_access
    FOR EACH ROW
    EXECUTE FUNCTION public.set_voice_agent_access_updated_at();

ALTER TABLE public.voice_agent_access ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voice_agent_access_select ON public.voice_agent_access;
CREATE POLICY rls_voice_agent_access_select
    ON public.voice_agent_access
    FOR SELECT
    USING (
        public.is_super_admin()
        OR public.is_company_admin(company_id)
        OR (
            access_type = 'employee'
            AND user_id = public.current_app_user_id()
            AND public.can_access_company(company_id)
        )
    );

DROP POLICY IF EXISTS rls_voice_agent_access_write ON public.voice_agent_access;
CREATE POLICY rls_voice_agent_access_write
    ON public.voice_agent_access
    FOR ALL
    USING (public.is_company_admin(company_id) OR public.is_super_admin())
    WITH CHECK (public.is_company_admin(company_id) OR public.is_super_admin());

COMMIT;
