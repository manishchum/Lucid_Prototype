-- ============================================================================
-- Migration: 20261230_01_voice_evaluation_profile_metrics.sql
-- Description: Adds dynamic DB-driven metric rules (prompt, threshold, enabled,
--              evaluator_type, blocking, severity) to voice_evaluation_profiles.
-- Execution:   Review and run in Supabase SQL Editor.
-- ============================================================================

BEGIN;

ALTER TABLE public.voice_evaluation_profiles
    ADD COLUMN IF NOT EXISTS metrics_config JSONB NOT NULL DEFAULT '[]'::jsonb;

COMMENT ON COLUMN public.voice_evaluation_profiles.metrics_config IS
    'Array of metric rule configs: [{metric_name, display_name, enabled, evaluator_type, prompt, threshold, blocking, severity_on_fail, failure_category}]';

COMMIT;
