-- Aggregate functions behind the developer "Content Insights" page.
-- Aggregates only (no names/emails). Callable ONLY by the backend (service_role).
-- Safe to re-run. All times in Asia/Kolkata (IST) where a clock hour/weekday is needed.
--
-- Common parameters:
--   p_company  uuid        NULL = all companies
--   p_from/p_to timestamptz  session start in [p_from, p_to)
--   p_surface  text        NULL = all, else 'web' | 'mobile'

-- 1) Per module + format: how much is consumed -------------------------------
CREATE OR REPLACE FUNCTION public.insights_module_consumption(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text
)
RETURNS TABLE (
    processed_module_id uuid, module_title text, content_type text,
    learners bigint, sessions bigint, total_seconds bigint, avg_seconds numeric,
    avg_progress_pct numeric, completed_sessions bigint, completion_pct numeric,
    avg_content_seconds numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    SELECT e.processed_module_id,
           COALESCE(max(e.module_title), max(pm.title))::text,
           e.content_type,
           count(DISTINCT e.user_id),
           count(*),
           COALESCE(sum(e.watched_seconds), 0)::bigint,
           round(avg(e.watched_seconds), 1),
           round(avg(e.progress_pct), 1),
           count(*) FILTER (WHERE e.completed),
           round(100.0 * count(*) FILTER (WHERE e.completed) / NULLIF(count(*), 0), 1),
           round(avg(NULLIF(e.content_duration_seconds, 0)), 1)
      FROM public.content_consumption_events e
      LEFT JOIN public.processed_modules pm ON pm.processed_module_id = e.processed_module_id
     WHERE e.started_at >= p_from AND e.started_at < p_to
       AND (p_company IS NULL OR e.company_id = p_company)
       AND (p_surface IS NULL OR e.surface = p_surface)
     GROUP BY e.processed_module_id, e.content_type
     ORDER BY count(DISTINCT e.user_id) DESC, e.processed_module_id, e.content_type;
$$;

-- 2) Peak times: IST weekday (1=Mon..7=Sun) x hour (0-23) --------------------
CREATE OR REPLACE FUNCTION public.insights_peak_times(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text
)
RETURNS TABLE (dow int, hour int, content_type text, sessions bigint, learners bigint)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    SELECT extract(isodow FROM e.started_at AT TIME ZONE 'Asia/Kolkata')::int,
           extract(hour   FROM e.started_at AT TIME ZONE 'Asia/Kolkata')::int,
           e.content_type,
           count(*),
           count(DISTINCT e.user_id)
      FROM public.content_consumption_events e
     WHERE e.started_at >= p_from AND e.started_at < p_to
       AND (p_company IS NULL OR e.company_id = p_company)
       AND (p_surface IS NULL OR e.surface = p_surface)
     GROUP BY 1, 2, 3
     ORDER BY 1, 2, 3;
$$;

-- 3) Format used (within range) vs quiz outcome, per module -------------------
-- Universe = users with a module_progress row viewed/completed in range, plus users with sessions in range.
-- Quiz result = latest attempt (retakes overwrite employee_assessments).
CREATE OR REPLACE FUNCTION public.insights_format_outcomes(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text
)
RETURNS TABLE (
    processed_module_id uuid, module_title text, format_group text,
    learners bigint, quizzed bigint, passed bigint, pass_rate numeric, avg_score_pct numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH ev AS (
        SELECT e.user_id, e.processed_module_id,
               bool_or(e.content_type = 'podcast') AS used_podcast,
               bool_or(e.content_type = 'video')   AS used_video
          FROM public.content_consumption_events e
         WHERE e.started_at >= p_from AND e.started_at < p_to
           AND (p_company IS NULL OR e.company_id = p_company)
           AND (p_surface IS NULL OR e.surface = p_surface)
         GROUP BY e.user_id, e.processed_module_id
    ),
    prog AS (
        SELECT mp.user_id, mp.processed_module_id, mp.quiz_score, mp.pass_status
          FROM public.module_progress mp
          JOIN public.users u ON u.user_id = mp.user_id
         WHERE (p_company IS NULL OR u.company_id = p_company)
           AND ( (mp.viewed_at >= p_from AND mp.viewed_at < p_to)
              OR ((mp.completed_at AT TIME ZONE 'UTC') >= p_from AND (mp.completed_at AT TIME ZONE 'UTC') < p_to) )
    ),
    base AS (
        SELECT user_id, processed_module_id FROM prog
        UNION
        SELECT user_id, processed_module_id FROM ev
    ),
    last_attempt AS (
        SELECT DISTINCT ON (ea.user_id, a.processed_module_id)
               ea.user_id, a.processed_module_id,
               ea.score * 100.0 / NULLIF(ea.max_score, 0) AS score_pct
          FROM public.employee_assessments ea
          JOIN public.assessments a ON a.assessment_id = ea.assessment_id
         WHERE COALESCE(lower(a.type), '') <> 'baseline'
         ORDER BY ea.user_id, a.processed_module_id, ea.completed_at DESC NULLS LAST
    ),
    joined AS (
        SELECT b.processed_module_id,
               CASE WHEN COALESCE(ev.used_podcast, false) AND COALESCE(ev.used_video, false) THEN 'both'
                    WHEN COALESCE(ev.used_podcast, false) THEN 'podcast_only'
                    WHEN COALESCE(ev.used_video, false)   THEN 'video_only'
                    ELSE 'neither' END AS format_group,
               (p.quiz_score IS NOT NULL OR la.score_pct IS NOT NULL) AS quizzed,
               (p.quiz_score IS NOT NULL AND COALESCE(p.pass_status, false)) AS passed,
               la.score_pct
          FROM base b
          LEFT JOIN ev ON ev.user_id = b.user_id AND ev.processed_module_id = b.processed_module_id
          LEFT JOIN prog p ON p.user_id = b.user_id AND p.processed_module_id = b.processed_module_id
          LEFT JOIN last_attempt la ON la.user_id = b.user_id AND la.processed_module_id = b.processed_module_id
    )
    SELECT j.processed_module_id,
           pm.title::text,
           j.format_group,
           count(*),
           count(*) FILTER (WHERE j.quizzed),
           count(*) FILTER (WHERE j.passed),
           round(100.0 * count(*) FILTER (WHERE j.passed) / NULLIF(count(*) FILTER (WHERE j.quizzed), 0), 1),
           round(avg(j.score_pct), 1)
      FROM joined j
      LEFT JOIN public.processed_modules pm ON pm.processed_module_id = j.processed_module_id
     GROUP BY j.processed_module_id, pm.title, j.format_group
     ORDER BY j.processed_module_id, j.format_group;
$$;

-- 4) Headline totals per format (+ an 'all' row for distinct learners) ---------
CREATE OR REPLACE FUNCTION public.insights_format_summary(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text
)
RETURNS TABLE (
    content_type text, sessions bigint, learners bigint, total_seconds bigint,
    avg_seconds numeric, avg_progress_pct numeric, completion_pct numeric
)
LANGUAGE sql STABLE SECURITY INVOKER SET search_path = public
AS $$
    WITH f AS (
        SELECT e.* FROM public.content_consumption_events e
         WHERE e.started_at >= p_from AND e.started_at < p_to
           AND (p_company IS NULL OR e.company_id = p_company)
           AND (p_surface IS NULL OR e.surface = p_surface)
    )
    SELECT x.ct, count(*), count(DISTINCT f.user_id),
           COALESCE(sum(f.watched_seconds), 0)::bigint,
           round(avg(f.watched_seconds), 1),
           round(avg(f.progress_pct), 1),
           round(100.0 * count(*) FILTER (WHERE f.completed) / NULLIF(count(*), 0), 1)
      FROM f
      CROSS JOIN LATERAL (VALUES (f.content_type), ('all')) AS x(ct)
     GROUP BY x.ct
     ORDER BY x.ct;
$$;

-- Backend-only: nobody else may call these.
REVOKE ALL ON FUNCTION public.insights_module_consumption(uuid, timestamptz, timestamptz, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.insights_peak_times(uuid, timestamptz, timestamptz, text)         FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.insights_format_outcomes(uuid, timestamptz, timestamptz, text)    FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.insights_format_summary(uuid, timestamptz, timestamptz, text)     FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.insights_module_consumption(uuid, timestamptz, timestamptz, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.insights_peak_times(uuid, timestamptz, timestamptz, text)         TO service_role;
GRANT EXECUTE ON FUNCTION public.insights_format_outcomes(uuid, timestamptz, timestamptz, text)    TO service_role;
GRANT EXECUTE ON FUNCTION public.insights_format_summary(uuid, timestamptz, timestamptz, text)     TO service_role;
