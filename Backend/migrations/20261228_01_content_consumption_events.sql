-- Podcast / explainer-video consumption sessions (one row per play session).
-- Source of truth for content insights; a copy of each finished session is forwarded to Mixpanel.
-- Written ONLY by the backend (service role) via POST /api/content-events.
-- Safe to re-run.

CREATE TABLE IF NOT EXISTS public.content_consumption_events (
    event_id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id               TEXT NOT NULL CHECK (char_length(session_id) BETWEEN 8 AND 64),
    user_id                  UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    company_id               UUID REFERENCES public.companies(company_id) ON DELETE CASCADE,
    processed_module_id      UUID NOT NULL REFERENCES public.processed_modules(processed_module_id) ON DELETE CASCADE,
    training_module_id       UUID,            -- processed_modules.original_module_id (Sprint module)
    module_title             TEXT,
    content_type             TEXT NOT NULL CHECK (content_type IN ('podcast', 'video')),
    language                 TEXT NOT NULL DEFAULT 'en' CHECK (char_length(language) <= 32),
    surface                  TEXT NOT NULL CHECK (surface IN ('web', 'mobile')),
    app_version              TEXT,
    watched_seconds          INTEGER NOT NULL DEFAULT 0 CHECK (watched_seconds >= 0 AND watched_seconds <= 86400),
    content_duration_seconds INTEGER NOT NULL DEFAULT 0 CHECK (content_duration_seconds >= 0 AND content_duration_seconds <= 86400),
    max_position_seconds     INTEGER NOT NULL DEFAULT 0 CHECK (max_position_seconds >= 0 AND max_position_seconds <= 86400),
    progress_pct             NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK (progress_pct >= 0 AND progress_pct <= 100),
    completed                BOOLEAN NOT NULL DEFAULT FALSE,
    started_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at               TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    mixpanel_sent_at         TIMESTAMPTZ,     -- set once the finished session was forwarded
    event_schema_version     SMALLINT NOT NULL DEFAULT 1,
    metadata                 JSONB NOT NULL DEFAULT '{}'::jsonb
);

-- A session id is only unique per user, so one user can never overwrite another user's session.
CREATE UNIQUE INDEX IF NOT EXISTS uq_cce_user_session
    ON public.content_consumption_events (user_id, session_id);

CREATE INDEX IF NOT EXISTS idx_cce_company_started
    ON public.content_consumption_events (company_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_cce_module_type
    ON public.content_consumption_events (processed_module_id, content_type);
CREATE INDEX IF NOT EXISTS idx_cce_user_module
    ON public.content_consumption_events (user_id, processed_module_id, content_type);
CREATE INDEX IF NOT EXISTS idx_cce_unsent
    ON public.content_consumption_events (updated_at)
    WHERE mixpanel_sent_at IS NULL;

-- Service-role only: RLS on, no policies, no direct client privileges.
ALTER TABLE public.content_consumption_events ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.content_consumption_events FROM anon, authenticated;
