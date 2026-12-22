-- ============================================================================
-- Migration: 20261216_01_voice_webhook_lifecycle_hardening.sql
-- Description: Extends public.voiceagent_webhook_events to support full
--              quarantine / authentication_failed / invalid_payload /
--              processing_failed lifecycle states and inbound deployment_id
--              tracking using low-lock NOT VALID + VALIDATE CONSTRAINT and
--              CONCURRENTLY index creation.
-- Execution:   DO NOT auto-execute. Review and run manually in Supabase SQL Editor.
--              (No BEGIN/COMMIT wrapper so CREATE INDEX CONCURRENTLY can run.)
-- ============================================================================

ALTER TABLE public.voiceagent_webhook_events
    ADD COLUMN IF NOT EXISTS deployment_id TEXT NULL,
    ADD COLUMN IF NOT EXISTS error_category TEXT NULL;

ALTER TABLE public.voiceagent_webhook_events
    DROP CONSTRAINT IF EXISTS voice_webhook_events_processing_status_check;

ALTER TABLE public.voiceagent_webhook_events
    DROP CONSTRAINT IF EXISTS voiceagent_webhook_events_processing_status_check;

ALTER TABLE public.voiceagent_webhook_events
    ADD CONSTRAINT voice_webhook_events_processing_status_check
        CHECK (
            processing_status IN (
                'received',
                'verified',
                'validated',
                'sanitized',
                'stored',
                'pending',
                'processing',
                'processed',
                'unmatched',
                'failed',
                'processing_failed',
                'quarantined',
                'invalid_signature',
                'authentication_failed',
                'invalid_payload'
            )
        ) NOT VALID;

ALTER TABLE public.voiceagent_webhook_events
    VALIDATE CONSTRAINT voice_webhook_events_processing_status_check;

-- Supabase SQL Editor wraps multi-statement scripts in an implicit transaction,
-- so CREATE INDEX CONCURRENTLY cannot run inside the same script.
CREATE INDEX IF NOT EXISTS idx_voiceagent_webhook_events_deployment_id
    ON public.voiceagent_webhook_events(deployment_id)
    WHERE deployment_id IS NOT NULL;

NOTIFY pgrst, 'reload schema';
