-- ============================================================================
-- Migration: 20261209_deduplicate_outbound_campaigns.sql
-- Description: Deduplicates public.outbound_campaigns down to one canonical
--              global catalog row per (provider, sarvam_campaign_id), migrating
--              any voice_agent_access and voice_agent_sync_logs references
--              before deleting duplicate rows.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

DO $$
DECLARE
    rec RECORD;
BEGIN
    FOR rec IN
        SELECT
            oc.id AS old_id,
            canon.canonical_id
        FROM public.outbound_campaigns oc
        JOIN (
            SELECT DISTINCT ON (provider, sarvam_campaign_id)
                id AS canonical_id,
                provider,
                sarvam_campaign_id
            FROM public.outbound_campaigns
            ORDER BY
                provider,
                sarvam_campaign_id,
                is_global DESC,
                (company_id IS NULL) DESC,
                (company_id = 'bc335f5e-e0a4-48ee-94d1-4d47f06ccb6d'::uuid) DESC,
                updated_at DESC
        ) canon
          ON canon.provider = oc.provider
         AND canon.sarvam_campaign_id = oc.sarvam_campaign_id
        WHERE oc.id <> canon.canonical_id
    LOOP
        -- Migrate company-level allocations
        INSERT INTO public.voice_agent_access (
            company_id, campaign_id, user_id, access_type, is_active, granted_by, created_at, updated_at
        )
        SELECT
            vaa.company_id, rec.canonical_id, NULL, 'company', vaa.is_active, vaa.granted_by, vaa.created_at, vaa.updated_at
        FROM public.voice_agent_access vaa
        WHERE vaa.campaign_id = rec.old_id
          AND vaa.access_type = 'company'
        ON CONFLICT (company_id, campaign_id) WHERE access_type = 'company'
        DO UPDATE SET is_active = public.voice_agent_access.is_active OR EXCLUDED.is_active;

        -- Migrate employee-level permissions
        INSERT INTO public.voice_agent_access (
            company_id, campaign_id, user_id, access_type, is_active, granted_by, created_at, updated_at
        )
        SELECT
            vaa.company_id, rec.canonical_id, vaa.user_id, 'employee', vaa.is_active, vaa.granted_by, vaa.created_at, vaa.updated_at
        FROM public.voice_agent_access vaa
        WHERE vaa.campaign_id = rec.old_id
          AND vaa.access_type = 'employee'
        ON CONFLICT (company_id, campaign_id, user_id) WHERE access_type = 'employee'
        DO UPDATE SET is_active = public.voice_agent_access.is_active OR EXCLUDED.is_active;

        -- Re-point historical execution/webhook logs
        UPDATE public.voice_agent_sync_logs
        SET campaign_id = rec.canonical_id
        WHERE campaign_id = rec.old_id;

        -- Delete duplicate access & campaign row
        DELETE FROM public.voice_agent_access WHERE campaign_id = rec.old_id;
        DELETE FROM public.outbound_campaigns WHERE id = rec.old_id;
    END LOOP;

    -- Mark remaining canonical rows as global catalog records
    UPDATE public.outbound_campaigns
    SET
        is_global = true,
        company_id = NULL,
        catalog_status = COALESCE(NULLIF(catalog_status, ''), 'active');
END $$;
