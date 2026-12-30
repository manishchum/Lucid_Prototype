-- Append-only log of every quiz attempt (employee_assessments is upserted, so a retake overwrites).
-- Written only by the backend (service role). Not readable by app users.
-- Safe to re-run.

CREATE TABLE IF NOT EXISTS public.quiz_attempt_log (
    attempt_id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id             uuid NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    -- always the user's own company (never taken from the assessment row)
    company_id          uuid REFERENCES public.companies(company_id) ON DELETE CASCADE,
    processed_module_id uuid NOT NULL REFERENCES public.processed_modules(processed_module_id) ON DELETE CASCADE,
    assessment_id       uuid,
    assessment_type     text,
    score               integer NOT NULL CHECK (score >= 0),
    max_score           integer NOT NULL CHECK (max_score >= 0),
    score_pct           numeric(5,1) NOT NULL CHECK (score_pct >= 0 AND score_pct <= 100),
    passed              boolean,
    attempted_at        timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_qal_user_module ON public.quiz_attempt_log (user_id, processed_module_id, attempted_at DESC);
CREATE INDEX IF NOT EXISTS idx_qal_company_time ON public.quiz_attempt_log (company_id, attempted_at DESC);

ALTER TABLE public.quiz_attempt_log ENABLE ROW LEVEL SECURITY;      -- no policies: only the service role can touch it
REVOKE ALL ON public.quiz_attempt_log FROM anon, authenticated;
