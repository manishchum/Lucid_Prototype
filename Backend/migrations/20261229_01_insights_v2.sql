-- Content Insights v2: learner-level metrics, internal-staff exclusion, language, timezone,
-- unconsumed modules, trend and health. ADDITIVE: new functions are named insights_v2_*; the old
-- insights_* functions stay until the cleanup migration, so the previous backend keeps working.
--
-- All functions: aggregates only (no names/emails), SECURITY INVOKER, callable only by service_role.
-- Safe to re-run.
--
-- Common filter parameters
--   p_company           uuid         NULL = all companies
--   p_from / p_to       timestamptz  session start in [p_from, p_to)
--   p_surface           text         NULL = all, else 'web' | 'mobile'
--   p_language          text         NULL = all, else a stored language name ('en', 'hinglish', ...)
--   p_exclude_internal  boolean      true = drop users whose email domain is in p_internal_domains
--   p_internal_domains  text[]       lower-case domains, e.g. {'workfloww.ai'}
--   p_tz                text         IANA timezone (validated by the backend allow-list)

-- 0) helpers --------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_internal_email(p_email text, p_domains text[])
RETURNS boolean
LANGUAGE sql IMMUTABLE
AS $$ SELECT COALESCE(split_part(lower(p_email), '@', 2) = ANY (p_domains), false) $$;

CREATE OR REPLACE FUNCTION public.insights_v2_events(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[]
)
RETURNS SETOF public.content_consumption_events
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    SELECT e.*
      FROM public.content_consumption_events e
      LEFT JOIN public.users u ON u.user_id = e.user_id
     WHERE e.started_at >= p_from AND e.started_at < p_to
       AND (p_company  IS NULL OR e.company_id = p_company)
       AND (p_surface  IS NULL OR e.surface    = p_surface)
       AND (p_language IS NULL OR e.language   = p_language)
       AND NOT (COALESCE(p_exclude_internal, false) AND public.insights_v2_internal_email(u.email, p_internal_domains));
$$;

-- 1) per module + format, learner level -------------------------------------------------------------
-- One unit = (learner, module, format). Sessions are rolled up first, so a learner who finishes over two
-- sittings counts once, and "watched %" is total time played / content length (capped at 100).
-- Completed = any session completed OR total watched >= 90% of the content length.
-- openers = learners with a module_progress row (range independent); reach = learners / openers.
CREATE OR REPLACE FUNCTION public.insights_v2_consumption(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[]
)
RETURNS TABLE (
    processed_module_id uuid, module_title text, content_type text,
    learners bigint, sessions bigint, total_seconds bigint,
    avg_seconds numeric, avg_seconds_per_learner numeric,
    avg_progress_pct numeric, avg_watched_pct numeric,
    completion_pct numeric, completed_learners bigint,
    avg_content_seconds numeric, openers bigint, reach_pct numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH f AS (
        SELECT * FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains)
    ),
    lm AS (
        SELECT f.processed_module_id, f.content_type, f.user_id,
               count(*)                         AS sessions,
               sum(f.watched_seconds)           AS watched,
               max(f.content_duration_seconds)  AS dur,
               max(f.progress_pct)              AS furthest,
               bool_or(f.completed)             AS any_completed,
               max(f.module_title)              AS title
          FROM f
         GROUP BY f.processed_module_id, f.content_type, f.user_id
    ),
    lm2 AS (
        SELECT lm.*,
               CASE WHEN lm.dur > 0 THEN LEAST(100.0, lm.watched * 100.0 / lm.dur) END AS watched_pct,
               (lm.any_completed OR (lm.dur > 0 AND lm.watched >= lm.dur * 0.9))       AS completed
          FROM lm
    ),
    op AS (
        SELECT mp.processed_module_id, count(DISTINCT mp.user_id) AS n
          FROM public.module_progress mp
          JOIN public.users u ON u.user_id = mp.user_id
         WHERE (p_company IS NULL OR u.company_id = p_company)
           AND NOT (COALESCE(p_exclude_internal, false) AND public.insights_v2_internal_email(u.email, p_internal_domains))
         GROUP BY mp.processed_module_id
    )
    SELECT l.processed_module_id,
           COALESCE(pm.title, max(l.title))::text,
           l.content_type,
           count(*)::bigint,
           sum(l.sessions)::bigint,
           sum(l.watched)::bigint,
           round(sum(l.watched)::numeric / NULLIF(sum(l.sessions), 0), 1),
           round(sum(l.watched)::numeric / NULLIF(count(*), 0), 1),
           round(avg(l.furthest), 1),
           round(avg(l.watched_pct), 1),
           round(100.0 * count(*) FILTER (WHERE l.completed) / NULLIF(count(*), 0), 1),
           (count(*) FILTER (WHERE l.completed))::bigint,
           round(avg(NULLIF(l.dur, 0)), 1),
           COALESCE(op.n, 0)::bigint,
           CASE WHEN COALESCE(op.n, 0) > 0 THEN round(LEAST(100.0, 100.0 * count(*) / op.n), 1) END
      FROM lm2 l
      LEFT JOIN public.processed_modules pm ON pm.processed_module_id = l.processed_module_id
      LEFT JOIN op ON op.processed_module_id = l.processed_module_id
     GROUP BY l.processed_module_id, pm.title, l.content_type, op.n
     ORDER BY count(*) DESC, l.processed_module_id, l.content_type;
$$;

-- 2) headline per format (+ 'all'), same learner-level units ------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_summary(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[]
)
RETURNS TABLE (
    content_type text, sessions bigint, learners bigint, total_seconds bigint,
    avg_seconds numeric, avg_progress_pct numeric, avg_watched_pct numeric, completion_pct numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH f AS (
        SELECT * FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains)
    ),
    lm AS (
        SELECT f.processed_module_id, f.content_type, f.user_id,
               count(*) AS sessions, sum(f.watched_seconds) AS watched,
               max(f.content_duration_seconds) AS dur, max(f.progress_pct) AS furthest,
               bool_or(f.completed) AS any_completed
          FROM f GROUP BY f.processed_module_id, f.content_type, f.user_id
    ),
    lm2 AS (
        SELECT lm.*,
               CASE WHEN lm.dur > 0 THEN LEAST(100.0, lm.watched * 100.0 / lm.dur) END AS watched_pct,
               (lm.any_completed OR (lm.dur > 0 AND lm.watched >= lm.dur * 0.9))       AS completed
          FROM lm
    )
    SELECT x.ct,
           sum(l.sessions)::bigint,
           count(DISTINCT l.user_id)::bigint,
           COALESCE(sum(l.watched), 0)::bigint,
           round(sum(l.watched)::numeric / NULLIF(sum(l.sessions), 0), 1),
           round(avg(l.furthest), 1),
           round(avg(l.watched_pct), 1),
           round(100.0 * count(*) FILTER (WHERE l.completed) / NULLIF(count(*), 0), 1)
      FROM lm2 l
      CROSS JOIN LATERAL (VALUES (l.content_type), ('all')) AS x(ct)
     GROUP BY x.ct
     ORDER BY x.ct;
$$;

-- 3) peak times in the chosen timezone (isodow 1=Mon..7=Sun) --------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_peak_times(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[], p_tz text
)
RETURNS TABLE (dow int, hour int, content_type text, sessions bigint, learners bigint, watched_seconds bigint)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    SELECT extract(isodow FROM e.started_at AT TIME ZONE p_tz)::int,
           extract(hour   FROM e.started_at AT TIME ZONE p_tz)::int,
           e.content_type,
           count(*)::bigint,
           count(DISTINCT e.user_id)::bigint,
           COALESCE(sum(e.watched_seconds), 0)::bigint
      FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains) e
     GROUP BY 1, 2, 3
     ORDER BY 1, 2, 3;
$$;

-- 4) format used vs quiz outcome --------------------------------------------------------------------
-- Only sessions that started BEFORE the learner's latest quiz attempt are attributed to that attempt.
-- A learner whose only plays came after the quiz is left out (the play cannot have influenced it).
-- "neither" = activity without a tracked play, and only counted when the activity is after tracking began
-- (p_tracking_from), so pre-tracking history does not flood the group.
CREATE OR REPLACE FUNCTION public.insights_v2_outcomes(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[], p_tracking_from timestamptz
)
RETURNS TABLE (
    processed_module_id uuid, module_title text, format_group text,
    learners bigint, quizzed bigint, passed bigint, pass_rate numeric, avg_score_pct numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH last_attempt AS (
        SELECT DISTINCT ON (ea.user_id, a.processed_module_id)
               ea.user_id, a.processed_module_id,
               ea.score * 100.0 / NULLIF(ea.max_score, 0)                 AS score_pct,
               (ea.completed_at AT TIME ZONE 'UTC')                       AS attempt_at
          FROM public.employee_assessments ea
          JOIN public.assessments a ON a.assessment_id = ea.assessment_id
         WHERE COALESCE(lower(a.type), '') <> 'baseline'
         ORDER BY ea.user_id, a.processed_module_id, ea.completed_at DESC NULLS LAST
    ),
    f AS (
        SELECT * FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains)
    ),
    ev AS (
        SELECT f.user_id, f.processed_module_id,
               bool_or(f.content_type = 'podcast' AND (la.attempt_at IS NULL OR f.started_at <= la.attempt_at)) AS used_podcast,
               bool_or(f.content_type = 'video'   AND (la.attempt_at IS NULL OR f.started_at <= la.attempt_at)) AS used_video,
               bool_or(la.attempt_at IS NULL OR f.started_at <= la.attempt_at)                                  AS any_before
          FROM f
          LEFT JOIN last_attempt la ON la.user_id = f.user_id AND la.processed_module_id = f.processed_module_id
         GROUP BY f.user_id, f.processed_module_id
    ),
    prog AS (
        SELECT mp.user_id, mp.processed_module_id, mp.quiz_score, mp.pass_status,
               GREATEST(mp.viewed_at, (mp.completed_at AT TIME ZONE 'UTC')) AS activity_at
          FROM public.module_progress mp
          JOIN public.users u ON u.user_id = mp.user_id
         WHERE (p_company IS NULL OR u.company_id = p_company)
           AND NOT (COALESCE(p_exclude_internal, false) AND public.insights_v2_internal_email(u.email, p_internal_domains))
           AND ( (mp.viewed_at >= p_from AND mp.viewed_at < p_to)
              OR ((mp.completed_at AT TIME ZONE 'UTC') >= p_from AND (mp.completed_at AT TIME ZONE 'UTC') < p_to) )
    ),
    base AS (
        SELECT user_id, processed_module_id FROM prog
        UNION
        SELECT user_id, processed_module_id FROM ev
    ),
    joined AS (
        SELECT b.processed_module_id,
               CASE WHEN COALESCE(ev.used_podcast, false) AND COALESCE(ev.used_video, false) THEN 'both'
                    WHEN COALESCE(ev.used_podcast, false) THEN 'podcast_only'
                    WHEN COALESCE(ev.used_video, false)   THEN 'video_only'
                    ELSE 'neither' END AS format_group,
               (p.quiz_score IS NOT NULL OR la.score_pct IS NOT NULL)                AS quizzed,
               (p.quiz_score IS NOT NULL AND COALESCE(p.pass_status, false))         AS passed,
               la.score_pct
          FROM base b
          LEFT JOIN ev   ON ev.user_id = b.user_id AND ev.processed_module_id = b.processed_module_id
          LEFT JOIN prog p ON p.user_id = b.user_id AND p.processed_module_id = b.processed_module_id
          LEFT JOIN last_attempt la ON la.user_id = b.user_id AND la.processed_module_id = b.processed_module_id
         WHERE NOT (ev.user_id IS NOT NULL AND NOT ev.any_before)
           AND (ev.user_id IS NOT NULL OR p_tracking_from IS NULL OR p.activity_at >= p_tracking_from)
    )
    SELECT j.processed_module_id,
           pm.title::text,
           j.format_group,
           count(*)::bigint,
           (count(*) FILTER (WHERE j.quizzed))::bigint,
           (count(*) FILTER (WHERE j.passed))::bigint,
           round(100.0 * count(*) FILTER (WHERE j.passed) / NULLIF(count(*) FILTER (WHERE j.quizzed), 0), 1),
           round(avg(j.score_pct), 1)
      FROM joined j
      LEFT JOIN public.processed_modules pm ON pm.processed_module_id = j.processed_module_id
     GROUP BY j.processed_module_id, pm.title, j.format_group
     ORDER BY j.processed_module_id, j.format_group;
$$;

-- 5) language breakdown (learner level within a language) ------------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_languages(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[]
)
RETURNS TABLE (
    language text, content_type text, learners bigint, sessions bigint, total_seconds bigint, avg_watched_pct numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH f AS (
        SELECT * FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains)
    ),
    lm AS (
        SELECT f.language, f.content_type, f.user_id, f.processed_module_id,
               count(*) AS sessions, sum(f.watched_seconds) AS watched, max(f.content_duration_seconds) AS dur
          FROM f GROUP BY f.language, f.content_type, f.user_id, f.processed_module_id
    )
    SELECT l.language, l.content_type,
           count(DISTINCT l.user_id)::bigint,
           sum(l.sessions)::bigint,
           COALESCE(sum(l.watched), 0)::bigint,
           round(avg(CASE WHEN l.dur > 0 THEN LEAST(100.0, l.watched * 100.0 / l.dur) END), 1)
      FROM lm l
     GROUP BY l.language, l.content_type
     ORDER BY sum(l.sessions) DESC, l.language, l.content_type;
$$;

-- 6) modules that have media but no plays in range --------------------------------------------------------
-- has_podcast / has_video look at the selected language's file only when p_language is set
-- (en = the default audio_url/video_url column). Returns only modules where the format exists.
CREATE OR REPLACE FUNCTION public.insights_v2_unconsumed(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[]
)
RETURNS TABLE (processed_module_id uuid, module_title text, has_podcast boolean, has_video boolean, openers bigint)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH played AS (
        SELECT DISTINCT f.processed_module_id
          FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains) f
    ),
    op AS (
        SELECT mp.processed_module_id, count(DISTINCT mp.user_id) AS n
          FROM public.module_progress mp
          JOIN public.users u ON u.user_id = mp.user_id
         WHERE (p_company IS NULL OR u.company_id = p_company)
           AND NOT (COALESCE(p_exclude_internal, false) AND public.insights_v2_internal_email(u.email, p_internal_domains))
         GROUP BY mp.processed_module_id
    ),
    media AS (
        SELECT pm.processed_module_id, pm.title,
               CASE COALESCE(p_language, '*')
                    WHEN '*'        THEN (COALESCE(btrim(pm.audio_url), '') <> '' OR COALESCE(btrim(pm.audio_url_hinglish), '') <> ''
                                       OR COALESCE(btrim(pm.audio_url_german), '') <> '' OR COALESCE(btrim(pm.audio_url_spanish), '') <> ''
                                       OR COALESCE(btrim(pm.audio_url_french), '') <> '' OR COALESCE(btrim(pm.audio_url_kannada), '') <> ''
                                       OR COALESCE(btrim(pm.audio_url_bengali), '') <> '')
                    WHEN 'en'       THEN COALESCE(btrim(pm.audio_url), '') <> ''
                    WHEN 'hinglish' THEN COALESCE(btrim(pm.audio_url_hinglish), '') <> ''
                    WHEN 'german'   THEN COALESCE(btrim(pm.audio_url_german), '') <> ''
                    WHEN 'spanish'  THEN COALESCE(btrim(pm.audio_url_spanish), '') <> ''
                    WHEN 'french'   THEN COALESCE(btrim(pm.audio_url_french), '') <> ''
                    WHEN 'kannada'  THEN COALESCE(btrim(pm.audio_url_kannada), '') <> ''
                    WHEN 'bengali'  THEN COALESCE(btrim(pm.audio_url_bengali), '') <> ''
                    ELSE false END AS has_podcast,
               CASE COALESCE(p_language, '*')
                    WHEN '*'        THEN (COALESCE(btrim(pm.video_url), '') <> '' OR COALESCE(btrim(pm.video_url_hinglish), '') <> ''
                                       OR COALESCE(btrim(pm.video_url_german), '') <> '' OR COALESCE(btrim(pm.video_url_spanish), '') <> ''
                                       OR COALESCE(btrim(pm.video_url_french), '') <> '' OR COALESCE(btrim(pm.video_url_kannada), '') <> ''
                                       OR COALESCE(btrim(pm.video_url_bengali), '') <> '')
                    WHEN 'en'       THEN COALESCE(btrim(pm.video_url), '') <> ''
                    WHEN 'hinglish' THEN COALESCE(btrim(pm.video_url_hinglish), '') <> ''
                    WHEN 'german'   THEN COALESCE(btrim(pm.video_url_german), '') <> ''
                    WHEN 'spanish'  THEN COALESCE(btrim(pm.video_url_spanish), '') <> ''
                    WHEN 'french'   THEN COALESCE(btrim(pm.video_url_french), '') <> ''
                    WHEN 'kannada'  THEN COALESCE(btrim(pm.video_url_kannada), '') <> ''
                    WHEN 'bengali'  THEN COALESCE(btrim(pm.video_url_bengali), '') <> ''
                    ELSE false END AS has_video
          FROM public.processed_modules pm
          JOIN public.training_modules tm ON tm.module_id = pm.original_module_id
         WHERE (p_company IS NULL OR tm.company_id = p_company)
    )
    SELECT m.processed_module_id, m.title::text, m.has_podcast, m.has_video, COALESCE(op.n, 0)::bigint
      FROM media m
      LEFT JOIN op ON op.processed_module_id = m.processed_module_id
     WHERE (m.has_podcast OR m.has_video)
       AND NOT EXISTS (SELECT 1 FROM played p WHERE p.processed_module_id = m.processed_module_id)
     ORDER BY COALESCE(op.n, 0) DESC, m.title NULLS LAST, m.processed_module_id;
$$;

-- 7) trend per local day ---------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_daily(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[], p_tz text
)
RETURNS TABLE (day text, content_type text, sessions bigint, learners bigint, total_seconds bigint)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    SELECT to_char(e.started_at AT TIME ZONE p_tz, 'YYYY-MM-DD'),
           e.content_type,
           count(*)::bigint,
           count(DISTINCT e.user_id)::bigint,
           COALESCE(sum(e.watched_seconds), 0)::bigint
      FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains) e
     GROUP BY 1, 2
     ORDER BY 1, 2;
$$;

-- 8) ingestion health (ignores date range and language) ----------------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_health(
    p_company uuid, p_surface text, p_exclude_internal boolean, p_internal_domains text[],
    p_tz text, p_now timestamptz
)
RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH f AS (
        SELECT e.*
          FROM public.content_consumption_events e
          LEFT JOIN public.users u ON u.user_id = e.user_id
         WHERE (p_company IS NULL OR e.company_id = p_company)
           AND (p_surface IS NULL OR e.surface = p_surface)
           AND NOT (COALESCE(p_exclude_internal, false) AND public.insights_v2_internal_email(u.email, p_internal_domains))
    ),
    days AS (
        SELECT d::date AS d
          FROM generate_series(((p_now AT TIME ZONE p_tz)::date - 13)::timestamp, (p_now AT TIME ZONE p_tz)::date::timestamp, interval '1 day') AS d
    ),
    per_day AS (
        SELECT (f.started_at AT TIME ZONE p_tz)::date AS day, count(*) AS n
          FROM f WHERE f.started_at >= p_now - interval '15 days' AND f.started_at < p_now + interval '1 day'
         GROUP BY 1
    )
    SELECT jsonb_build_object(
        'last_received_at', (SELECT max(f.updated_at) FROM f WHERE f.updated_at <= p_now + interval '1 day'),
        'per_day', (SELECT COALESCE(jsonb_agg(jsonb_build_object('day', to_char(d.d, 'YYYY-MM-DD'), 'sessions', COALESCE(pd.n, 0)) ORDER BY d.d), '[]'::jsonb)
                      FROM days d LEFT JOIN per_day pd ON pd.day = d.d),
        'by_surface', (SELECT COALESCE(jsonb_agg(jsonb_build_object('surface', s.surface, 'sessions', s.n) ORDER BY s.surface), '[]'::jsonb)
                         FROM (SELECT f.surface, count(*) AS n FROM f
                                WHERE f.started_at >= p_now - interval '14 days' AND f.started_at < p_now + interval '1 day'
                                GROUP BY f.surface) s),
        'by_app_version', (SELECT COALESCE(jsonb_agg(jsonb_build_object('surface', v.surface, 'app_version', v.app_version, 'sessions', v.n)
                                                     ORDER BY v.surface, v.app_version NULLS FIRST), '[]'::jsonb)
                             FROM (SELECT f.surface, f.app_version, count(*) AS n FROM f
                                    WHERE f.started_at >= p_now - interval '14 days' AND f.started_at < p_now + interval '1 day'
                                    GROUP BY f.surface, f.app_version) v)
    );
$$;

-- 9) one module in detail ---------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_module_detail(
    p_module uuid,
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text, p_language text,
    p_exclude_internal boolean, p_internal_domains text[], p_tz text
)
RETURNS jsonb
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH f AS (
        SELECT * FROM public.insights_v2_events(p_company, p_from, p_to, p_surface, p_language, p_exclude_internal, p_internal_domains) e
         WHERE e.processed_module_id = p_module
    ),
    lm AS (
        SELECT f.content_type, f.language, f.user_id,
               count(*) AS sessions, sum(f.watched_seconds) AS watched,
               max(f.content_duration_seconds) AS dur, max(f.progress_pct) AS furthest,
               bool_or(f.completed) AS any_completed
          FROM f GROUP BY f.content_type, f.language, f.user_id
    ),
    lm2 AS (
        SELECT lm.*,
               CASE WHEN lm.dur > 0 THEN LEAST(100.0, lm.watched * 100.0 / lm.dur) END AS watched_pct,
               (lm.any_completed OR (lm.dur > 0 AND lm.watched >= lm.dur * 0.9))       AS completed
          FROM lm
    ),
    fmt_units AS (   -- a learner who used two languages of one format still counts once per format
        SELECT l.content_type, l.user_id, sum(l.sessions) AS sessions, sum(l.watched) AS watched,
               max(l.dur) AS dur, max(l.furthest) AS furthest, bool_or(l.any_completed) AS any_completed
          FROM lm2 l GROUP BY l.content_type, l.user_id
    ),
    fmt AS (
        SELECT u.content_type,
               count(*) AS learners, sum(u.sessions) AS sessions, sum(u.watched) AS total_seconds,
               round(avg(CASE WHEN u.dur > 0 THEN LEAST(100.0, u.watched * 100.0 / u.dur) END), 1) AS avg_watched_pct,
               round(avg(u.furthest), 1) AS avg_progress_pct,
               round(100.0 * count(*) FILTER (WHERE u.any_completed OR (u.dur > 0 AND u.watched >= u.dur * 0.9)) / NULLIF(count(*), 0), 1) AS completion_pct
          FROM fmt_units u GROUP BY u.content_type
    )
    SELECT jsonb_build_object(
        'module_title', (SELECT title FROM public.processed_modules WHERE processed_module_id = p_module),
        'by_format', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                          'content_type', x.content_type, 'learners', x.learners, 'sessions', x.sessions,
                          'total_seconds', COALESCE(x.total_seconds, 0), 'avg_watched_pct', x.avg_watched_pct,
                          'avg_progress_pct', x.avg_progress_pct, 'completion_pct', x.completion_pct) ORDER BY x.content_type), '[]'::jsonb)
                        FROM fmt x),
        'languages', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                          'language', y.language, 'content_type', y.content_type, 'learners', y.learners,
                          'sessions', y.sessions, 'total_seconds', y.total_seconds, 'avg_watched_pct', y.avg_watched_pct)
                          ORDER BY y.sessions DESC, y.language, y.content_type), '[]'::jsonb)
                        FROM (SELECT l.language, l.content_type, count(*) AS learners, sum(l.sessions) AS sessions,
                                     COALESCE(sum(l.watched), 0) AS total_seconds, round(avg(l.watched_pct), 1) AS avg_watched_pct
                                FROM lm2 l GROUP BY l.language, l.content_type) y),
        'surfaces', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                          'surface', s.surface, 'content_type', s.content_type, 'sessions', s.sessions, 'learners', s.learners)
                          ORDER BY s.surface, s.content_type), '[]'::jsonb)
                        FROM (SELECT f.surface, f.content_type, count(*) AS sessions, count(DISTINCT f.user_id) AS learners
                                FROM f GROUP BY f.surface, f.content_type) s),
        'daily', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                          'day', d.day, 'content_type', d.content_type, 'sessions', d.sessions,
                          'learners', d.learners, 'total_seconds', d.total_seconds) ORDER BY d.day, d.content_type), '[]'::jsonb)
                    FROM (SELECT to_char(f.started_at AT TIME ZONE p_tz, 'YYYY-MM-DD') AS day, f.content_type,
                                 count(*) AS sessions, count(DISTINCT f.user_id) AS learners,
                                 COALESCE(sum(f.watched_seconds), 0) AS total_seconds
                            FROM f GROUP BY 1, 2) d),
        'hours', (SELECT COALESCE(jsonb_agg(jsonb_build_object(
                          'hour', h.hour, 'content_type', h.content_type, 'sessions', h.sessions) ORDER BY h.hour, h.content_type), '[]'::jsonb)
                    FROM (SELECT extract(hour FROM f.started_at AT TIME ZONE p_tz)::int AS hour, f.content_type, count(*) AS sessions
                            FROM f GROUP BY 1, 2) h)
    );
$$;

-- 10) small lookups ---------------------------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.insights_v2_language_options()
RETURNS text[]
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$ SELECT COALESCE(array_agg(DISTINCT language ORDER BY language), ARRAY[]::text[]) FROM public.content_consumption_events $$;

CREATE OR REPLACE FUNCTION public.insights_v2_tracking_started()
RETURNS timestamptz
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$ SELECT min(started_at) FROM public.content_consumption_events $$;

-- Backend-only: nobody else may call any of these ----------------------------------------------------------------
DO $priv$
DECLARE r record;
BEGIN
    FOR r IN
        SELECT p.oid::regprocedure AS sig
          FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public' AND p.proname LIKE 'insights\_v2\_%'
    LOOP
        EXECUTE format('REVOKE ALL ON FUNCTION %s FROM PUBLIC, anon, authenticated', r.sig);
        EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO service_role', r.sig);
    END LOOP;
END
$priv$;
