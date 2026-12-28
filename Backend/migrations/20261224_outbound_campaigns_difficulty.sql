-- ============================================================================
-- Migration: 20261224_outbound_campaigns_difficulty.sql
-- Description: Adds nullable difficulty column to public.outbound_campaigns
--              so campaign difficulty is stored and fetched from the database.
-- Execution:   DO NOT auto-execute. Run manually in Supabase SQL Editor.
-- ============================================================================

BEGIN;

ALTER TABLE public.outbound_campaigns
    ADD COLUMN IF NOT EXISTS difficulty TEXT NULL;

ALTER TABLE public.outbound_campaigns
    DROP CONSTRAINT IF EXISTS chk_outbound_campaigns_difficulty;

ALTER TABLE public.outbound_campaigns
    ADD CONSTRAINT chk_outbound_campaigns_difficulty
        CHECK (difficulty IS NULL OR difficulty IN ('Easy', 'Medium', 'Hard'));

NOTIFY pgrst, 'reload schema';

COMMIT;
