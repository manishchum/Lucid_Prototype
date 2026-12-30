-- Adds "avg_watched_pct" to the consumption and summary functions.
--
--   avg_watched_pct  = average, per session, of watched_seconds / content length (capped at 100).
--                      Time actually played: skipping ahead does NOT raise it.
--   avg_progress_pct = (unchanged) average of the FURTHEST point reached. Skipping ahead raises it.
--
-- Sessions whose content length is unknown are left out of avg_watched_pct (NULL when none).
-- The return type changes, so the two functions are dropped and recreated (same transaction).
-- Safe to re-run.

BEGIN;

DROP FUNCTION IF EXISTS public.insights_module_consumption(uuid, timestamptz, timestamptz, text);
DROP FUNCTION IF EXISTS public.insights_format_summary(uuid, timestamptz, timestamptz, text);

CREATE FUNCTION public.insights_module_consumption(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text
)
RETURNS TABLE (
    processed_module_id uuid, module_title text, content_type text,
    learners bigint, sessions bigint, total_seconds bigint, avg_seconds numeric,
    avg_progress_pct numeric, completed_sessions bigint, completion_pct numeric,
    avg_content_seconds numeric, avg_watched_pct numeric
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
           round(avg(NULLIF(e.content_duration_seconds, 0)), 1),
           round(avg(LEAST(100.0, e.watched_seconds * 100.0 / e.content_duration_seconds))
                 FILTER (WHERE e.content_duration_seconds > 0), 1)
      FROM public.content_consumption_events e
      LEFT JOIN public.processed_modules pm ON pm.processed_module_id = e.processed_module_id
     WHERE e.started_at >= p_from AND e.started_at < p_to
       AND (p_company IS NULL OR e.company_id = p_company)
       AND (p_surface IS NULL OR e.surface = p_surface)
     GROUP BY e.processed_module_id, e.content_type
     ORDER BY count(DISTINCT e.user_id) DESC, e.processed_module_id, e.content_type;
$$;

CREATE FUNCTION public.insights_format_summary(
    p_company uuid, p_from timestamptz, p_to timestamptz, p_surface text
)
RETURNS TABLE (
    content_type text, sessions bigint, learners bigint, total_seconds bigint,
    avg_seconds numeric, avg_progress_pct numeric, completion_pct numeric,
    avg_watched_pct numeric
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
           round(100.0 * count(*) FILTER (WHERE f.completed) / NULLIF(count(*), 0), 1),
           round(avg(LEAST(100.0, f.watched_seconds * 100.0 / f.content_duration_seconds))
                 FILTER (WHERE f.content_duration_seconds > 0), 1)
      FROM f
      CROSS JOIN LATERAL (VALUES (f.content_type), ('all')) AS x(ct)
     GROUP BY x.ct
     ORDER BY x.ct;
$$;

REVOKE ALL ON FUNCTION public.insights_module_consumption(uuid, timestamptz, timestamptz, text) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.insights_format_summary(uuid, timestamptz, timestamptz, text)     FROM PUBLIC, anon, authenticated;
GRANT EXECUTE ON FUNCTION public.insights_module_consumption(uuid, timestamptz, timestamptz, text) TO service_role;
GRANT EXECUTE ON FUNCTION public.insights_format_summary(uuid, timestamptz, timestamptz, text)     TO service_role;

COMMIT;
