-- ============================================================================
-- Migration: 20261222_outbound_campaigns_input_variables.sql
-- Description: Adds dedicated input_variables JSONB NOT NULL DEFAULT '[]'::jsonb
--              column to public.outbound_campaigns as the single source of truth
--              for campaign-specific Excel input parameters.
--              Safely backfills from campaign_metadata->'input_variables' only
--              when present and input_variables is still empty.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase.
-- ============================================================================

BEGIN;

ALTER TABLE public.outbound_campaigns
    ADD COLUMN IF NOT EXISTS input_variables JSONB NOT NULL DEFAULT '[]'::jsonb;

ALTER TABLE public.outbound_campaigns
    DROP CONSTRAINT IF EXISTS chk_outbound_campaigns_input_variables_array;

ALTER TABLE public.outbound_campaigns
    ADD CONSTRAINT chk_outbound_campaigns_input_variables_array
        CHECK (jsonb_typeof(input_variables) = 'array');

-- Backfill from campaign_metadata->'input_variables' only when populated and dedicated column is empty
UPDATE public.outbound_campaigns
SET input_variables = campaign_metadata->'input_variables'
WHERE jsonb_typeof(campaign_metadata->'input_variables') = 'array'
  AND jsonb_array_length(campaign_metadata->'input_variables') > 0
  AND input_variables = '[]'::jsonb;

NOTIFY pgrst, 'reload schema';

COMMIT;
