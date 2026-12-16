-- ============================================================================
-- Migration: 20261214_02_voice_webhook_events.sql
-- Description: Creates public.voiceagent_webhook_events as a restrictive,
--              idempotent webhook inbox for Sarvam signed deliveries.
--              Supports stable provider_event_id when available, atomic
--              ARQ claiming via FOR UPDATE SKIP LOCKED, and scrubbing of
--              sensitive raw payloads after processing.
-- Target Env:  Development (tdfbbeeviegrzapznyfr) ONLY.
-- Execution:   DO NOT auto-execute. Review and run manually in DEV Supabase.
-- ============================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.voiceagent_webhook_events (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider           TEXT NOT NULL DEFAULT 'sarvam',
    event_type         TEXT NOT NULL
                           CHECK (event_type IN ('outbound_attempt', 'inbound_call', 'unknown')),
    provider_event_id  TEXT NULL,
    idempotency_key    TEXT NOT NULL,
    sarvam_campaign_id TEXT NULL,
    cohort_id          TEXT NULL,
    attempt_id         TEXT NULL,
    interaction_id     TEXT NULL,
    company_id         UUID NULL REFERENCES public.companies(company_id) ON DELETE SET NULL,
    signature_verified BOOLEAN NOT NULL DEFAULT false,
    delivery_timestamp TIMESTAMPTZ NULL,
    processing_status  TEXT NOT NULL DEFAULT 'pending'
                           CHECK (processing_status IN ('pending', 'processing', 'processed', 'unmatched', 'failed', 'invalid_signature')),
    retry_count        INTEGER NOT NULL DEFAULT 0 CHECK (retry_count >= 0),
    claimed_at         TIMESTAMPTZ NULL,
    claimed_by         TEXT NULL,
    -- Nullable so ARQ workers can scrub/nullify sensitive raw PII after normalizing
    -- into voiceagent_call_executions (or store minimal redacted envelope).
    payload            JSONB NULL,
    error_message      TEXT NULL,
    received_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    processed_at       TIMESTAMPTZ NULL,
    CONSTRAINT uq_voiceagent_webhook_events_provider_idempotency UNIQUE (provider, idempotency_key)
);

-- If the provider supplies a stable delivery/event ID, enforce uniqueness on it too
CREATE UNIQUE INDEX IF NOT EXISTS uq_voiceagent_webhook_events_provider_event_id
    ON public.voiceagent_webhook_events(provider, provider_event_id)
    WHERE provider_event_id IS NOT NULL;

-- Partial index for atomic ARQ worker claiming (FOR UPDATE SKIP LOCKED)
CREATE INDEX IF NOT EXISTS idx_voiceagent_webhook_events_claimable
    ON public.voiceagent_webhook_events(processing_status, received_at ASC)
    WHERE processing_status IN ('pending', 'unmatched');

CREATE INDEX IF NOT EXISTS idx_voiceagent_webhook_events_attempt_id
    ON public.voiceagent_webhook_events(attempt_id)
    WHERE attempt_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_webhook_events_interaction_id
    ON public.voiceagent_webhook_events(interaction_id)
    WHERE interaction_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_voiceagent_webhook_events_company_received
    ON public.voiceagent_webhook_events(company_id, received_at DESC)
    WHERE company_id IS NOT NULL;

-- Row-Level Security: Restrict raw webhook payloads to super admins / service_role only.
-- Invalid signatures and malformed payloads should be rejected at the HTTP edge (400/401)
-- or quarantined here with processing_status = 'invalid_signature' without exposing PII.
ALTER TABLE public.voiceagent_webhook_events ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_voiceagent_webhook_events_super_admin_all ON public.voiceagent_webhook_events;
CREATE POLICY rls_voiceagent_webhook_events_super_admin_all
    ON public.voiceagent_webhook_events
    FOR ALL
    TO authenticated
    USING (public.is_super_admin())
    WITH CHECK (public.is_super_admin());

NOTIFY pgrst, 'reload schema';

COMMIT;
