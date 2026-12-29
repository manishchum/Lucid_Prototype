-- CLEANUP. Apply ONLY after the new backend (insights_v2_* callers, no Mixpanel code) and the new web build
-- are live. Until then the previous release still calls the old functions and writes mixpanel_sent_at.
-- Safe to re-run.

-- Old v1 insights functions (replaced by insights_v2_*).
DROP FUNCTION IF EXISTS public.insights_module_consumption(uuid, timestamptz, timestamptz, text);
DROP FUNCTION IF EXISTS public.insights_peak_times(uuid, timestamptz, timestamptz, text);
DROP FUNCTION IF EXISTS public.insights_format_outcomes(uuid, timestamptz, timestamptz, text);
DROP FUNCTION IF EXISTS public.insights_format_summary(uuid, timestamptz, timestamptz, text);

-- Mixpanel is retired: nothing reads or writes these any more.
DROP INDEX IF EXISTS public.idx_cce_unsent;
ALTER TABLE public.content_consumption_events DROP COLUMN IF EXISTS mixpanel_sent_at;
