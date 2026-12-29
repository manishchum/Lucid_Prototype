-- Retention for podcast/video session rows: keep raw sessions 13 months, then roll them into a small
-- daily summary table and delete them. Scheduled weekly with pg_cron. Safe to re-run.
--
-- content_consumption_daily has NO foreign keys on purpose: the summary survives the deletion of a user,
-- module or company (the raw rows cascade away with them; aggregates carry no personal data).
-- "learners" is distinct per UTC day and is not additive across days.

CREATE TABLE IF NOT EXISTS public.content_consumption_daily (
    day                 date    NOT NULL,                       -- UTC calendar day
    company_id          uuid    NOT NULL,                       -- nil uuid when the session had no company
    processed_module_id uuid    NOT NULL,
    content_type        text    NOT NULL CHECK (content_type IN ('podcast', 'video')),
    surface             text    NOT NULL CHECK (surface IN ('web', 'mobile')),
    language            text    NOT NULL,
    module_title        text,
    sessions            integer NOT NULL,
    learners            integer NOT NULL,
    watched_seconds     bigint  NOT NULL,
    completed_sessions  integer NOT NULL,
    PRIMARY KEY (day, company_id, processed_module_id, content_type, surface, language)
);

ALTER TABLE public.content_consumption_daily ENABLE ROW LEVEL SECURITY;     -- no policies: service role only
REVOKE ALL ON public.content_consumption_daily FROM anon, authenticated;

-- Podcast seconds a learner listened to a module in sessions that have been purged. module_progress.
-- audio_listen_duration = baseline + the seconds still in content_consumption_events, so deleting old raw
-- rows never lowers a learner's total. Same data as audio_listen_duration, so no new personal data;
-- the rows disappear with the user or module (cascade).
CREATE TABLE IF NOT EXISTS public.content_listen_baseline (
    user_id             uuid   NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    processed_module_id uuid   NOT NULL REFERENCES public.processed_modules(processed_module_id) ON DELETE CASCADE,
    podcast_seconds     bigint NOT NULL DEFAULT 0 CHECK (podcast_seconds >= 0),
    PRIMARY KEY (user_id, processed_module_id)
);

ALTER TABLE public.content_listen_baseline ENABLE ROW LEVEL SECURITY;       -- no policies: service role only
REVOKE ALL ON public.content_listen_baseline FROM anon, authenticated;

-- Rolls whole UTC days older than p_months into the daily table, then deletes those raw rows.
-- The cutoff is always a UTC day boundary, so a day is never split between the two tables.
CREATE OR REPLACE FUNCTION public.insights_rollup_and_purge(p_months integer DEFAULT 13)
RETURNS TABLE (rolled_rows bigint, purged_rows bigint)
LANGUAGE plpgsql SECURITY INVOKER SET search_path = public
AS $$
DECLARE
    v_cutoff timestamptz;
    v_rolled bigint;
    v_purged bigint;
BEGIN
    IF p_months IS NULL OR p_months < 1 THEN
        RAISE EXCEPTION 'p_months must be at least 1';
    END IF;
    v_cutoff := date_trunc('day', (now() AT TIME ZONE 'UTC') - make_interval(months => p_months)) AT TIME ZONE 'UTC';

    INSERT INTO public.content_consumption_daily
        (day, company_id, processed_module_id, content_type, surface, language, module_title,
         sessions, learners, watched_seconds, completed_sessions)
    SELECT (e.started_at AT TIME ZONE 'UTC')::date,
           COALESCE(e.company_id, '00000000-0000-0000-0000-000000000000'::uuid),
           e.processed_module_id, e.content_type, e.surface, e.language,
           max(e.module_title),
           count(*)::integer,
           count(DISTINCT e.user_id)::integer,
           COALESCE(sum(e.watched_seconds), 0)::bigint,
           (count(*) FILTER (WHERE e.completed))::integer
      FROM public.content_consumption_events e
     WHERE e.started_at < v_cutoff
     GROUP BY 1, 2, 3, 4, 5, 6
    ON CONFLICT (day, company_id, processed_module_id, content_type, surface, language) DO UPDATE
       SET module_title = EXCLUDED.module_title, sessions = EXCLUDED.sessions, learners = EXCLUDED.learners,
           watched_seconds = EXCLUDED.watched_seconds, completed_sessions = EXCLUDED.completed_sessions;
    GET DIAGNOSTICS v_rolled = ROW_COUNT;

    -- Keep each learner's purged podcast seconds (added once: the rows are deleted in this same transaction).
    INSERT INTO public.content_listen_baseline (user_id, processed_module_id, podcast_seconds)
    SELECT e.user_id, e.processed_module_id, COALESCE(sum(e.watched_seconds), 0)::bigint
      FROM public.content_consumption_events e
     WHERE e.started_at < v_cutoff AND e.content_type = 'podcast'
     GROUP BY e.user_id, e.processed_module_id
    ON CONFLICT (user_id, processed_module_id) DO UPDATE
       SET podcast_seconds = public.content_listen_baseline.podcast_seconds + EXCLUDED.podcast_seconds;

    DELETE FROM public.content_consumption_events WHERE started_at < v_cutoff;
    GET DIAGNOSTICS v_purged = ROW_COUNT;

    RETURN QUERY SELECT v_rolled, v_purged;
END
$$;

REVOKE ALL ON FUNCTION public.insights_rollup_and_purge(integer) FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.insights_rollup_and_purge(integer) TO service_role;

-- Weekly, Sunday 21:30 UTC (= Monday 03:00 IST). Replaces an existing job of the same name.
DO $cron$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_cron') THEN
        PERFORM cron.unschedule(jobid) FROM cron.job WHERE jobname = 'insights-rollup-purge';
        PERFORM cron.schedule('insights-rollup-purge', '30 21 * * 0', 'SELECT public.insights_rollup_and_purge(13)');
    END IF;
END
$cron$;
