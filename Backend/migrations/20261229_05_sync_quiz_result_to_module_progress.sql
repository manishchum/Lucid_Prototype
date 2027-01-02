-- Copy every quiz result into module_progress in the same transaction as the report.
-- Why: Reports reads employee_assessments, "Quiz Attempted"/leaderboard read module_progress, and the
-- two separate server/app writes could leave a report with no score.
-- Run as one transaction. Safe to re-run.
-- Undo: see the bottom of this file.

SET LOCAL lock_timeout = '3s';

-- Writes the winning report for one user + module into module_progress.
-- A module quiz wins over a baseline; among the same type the latest wins.
CREATE OR REPLACE FUNCTION public.sync_quiz_to_module_progress(p_user_id uuid, p_processed_module_id uuid)
RETURNS void
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    r record;
    v_threshold numeric;
    v_pass boolean;
BEGIN
    SELECT e.score, e.max_score, e.feedback, e.completed_at
      INTO r
      FROM employee_assessments e
      JOIN assessments a ON a.assessment_id = e.assessment_id
     WHERE e.user_id = p_user_id
       AND a.processed_module_id = p_processed_module_id
       AND e.score IS NOT NULL
     ORDER BY (lower(coalesce(a.type, '')) <> 'baseline') DESC, e.completed_at DESC NULLS LAST
     LIMIT 1;

    IF NOT FOUND THEN
        RETURN;
    END IF;

    SELECT t.threshold_value
      INTO v_threshold
      FROM processed_modules p
      JOIN training_modules t ON t.module_id = p.original_module_id
     WHERE p.processed_module_id = p_processed_module_id;

    IF v_threshold IS NOT NULL AND coalesce(r.max_score, 0) > 0 THEN
        v_pass := (r.score * 100.0 / r.max_score) >= v_threshold;
    END IF;

    INSERT INTO module_progress AS m
        (user_id, processed_module_id, quiz_score, quiz_feedback, completed_at, pass_status)
    VALUES
        (p_user_id, p_processed_module_id, r.score, r.feedback,
         coalesce(r.completed_at, timezone('utc', now())), coalesce(v_pass, false))
    ON CONFLICT (user_id, processed_module_id) DO UPDATE
       SET quiz_score    = excluded.quiz_score,
           quiz_feedback = excluded.quiz_feedback,
           completed_at  = excluded.completed_at,
           pass_status   = coalesce(v_pass, m.pass_status);
END;
$fn$;

CREATE OR REPLACE FUNCTION public.trg_sync_quiz_to_module_progress()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = public
AS $fn$
DECLARE
    v_pm uuid;
BEGIN
    -- A failure here must never stop the report from being saved.
    BEGIN
        SELECT processed_module_id INTO v_pm FROM assessments WHERE assessment_id = NEW.assessment_id;
        IF v_pm IS NOT NULL AND NEW.user_id IS NOT NULL THEN
            PERFORM sync_quiz_to_module_progress(NEW.user_id, v_pm);
        END IF;
    EXCEPTION WHEN OTHERS THEN
        RAISE WARNING 'quiz sync failed for employee_assessment %: %', NEW.employee_assessment_id, SQLERRM;
    END;
    RETURN NEW;
END;
$fn$;

-- Neither function is meant to be called by app users.
REVOKE ALL ON FUNCTION public.sync_quiz_to_module_progress(uuid, uuid) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.trg_sync_quiz_to_module_progress() FROM PUBLIC, anon, authenticated;

DROP TRIGGER IF EXISTS employee_assessments_sync_quiz ON public.employee_assessments;
CREATE TRIGGER employee_assessments_sync_quiz
    AFTER INSERT OR UPDATE OF score, max_score, feedback, completed_at, assessment_id
    ON public.employee_assessments
    FOR EACH ROW
    EXECUTE FUNCTION public.trg_sync_quiz_to_module_progress();

-- One-time repair: pairs whose winning report is missing from, or differs from, module_progress.
CREATE TABLE IF NOT EXISTS public.module_progress_backup_20261229_05 AS
WITH winner AS (
    SELECT DISTINCT ON (e.user_id, a.processed_module_id)
           e.user_id, a.processed_module_id, e.score, lower(coalesce(a.type, '')) AS assessment_type
      FROM employee_assessments e
      JOIN assessments a ON a.assessment_id = e.assessment_id
     WHERE e.score IS NOT NULL AND e.user_id IS NOT NULL AND a.processed_module_id IS NOT NULL
     ORDER BY e.user_id, a.processed_module_id,
              (lower(coalesce(a.type, '')) <> 'baseline') DESC, e.completed_at DESC NULLS LAST
)
SELECT w.user_id AS sync_user_id,
       w.processed_module_id AS sync_processed_module_id,
       (m.module_progress_id IS NOT NULL) AS row_existed,
       m.module_progress_id, m.quiz_score, m.quiz_feedback, m.completed_at, m.pass_status
  FROM winner w
  LEFT JOIN module_progress m
    ON m.user_id = w.user_id AND m.processed_module_id = w.processed_module_id
 WHERE m.quiz_score IS DISTINCT FROM w.score
   AND w.assessment_type <> 'baseline';  -- old baseline reports are left alone: no newly "attempted" modules

ALTER TABLE public.module_progress_backup_20261229_05 ENABLE ROW LEVEL SECURITY;  -- no policies: service role only
REVOKE ALL ON public.module_progress_backup_20261229_05 FROM anon, authenticated;

SELECT public.sync_quiz_to_module_progress(sync_user_id, sync_processed_module_id)
  FROM public.module_progress_backup_20261229_05;

-- Undo:
--   DROP TRIGGER employee_assessments_sync_quiz ON public.employee_assessments;
--   DROP FUNCTION public.trg_sync_quiz_to_module_progress();
--   DROP FUNCTION public.sync_quiz_to_module_progress(uuid, uuid);
--   UPDATE module_progress m SET quiz_score = b.quiz_score, quiz_feedback = b.quiz_feedback,
--          completed_at = b.completed_at, pass_status = b.pass_status
--     FROM module_progress_backup_20261229_05 b
--    WHERE b.row_existed AND m.module_progress_id = b.module_progress_id;
--   DELETE FROM module_progress m USING module_progress_backup_20261229_05 b
--    WHERE NOT b.row_existed AND m.user_id = b.sync_user_id AND m.processed_module_id = b.sync_processed_module_id;
