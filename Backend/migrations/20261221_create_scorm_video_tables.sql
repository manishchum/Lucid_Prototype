CREATE TABLE IF NOT EXISTS public.scorm_video_jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    processed_module_id uuid NOT NULL REFERENCES public.processed_modules(processed_module_id),
    status text NOT NULL DEFAULT 'pending',
    current_stage text,
    progress integer NOT NULL DEFAULT 0,
    avatar_mode text NOT NULL DEFAULT 'template_avatar',
    error text,
    job_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS scorm_video_jobs_status_idx
    ON public.scorm_video_jobs(status, created_at);
CREATE INDEX IF NOT EXISTS scorm_video_jobs_module_idx
    ON public.scorm_video_jobs(processed_module_id);

CREATE TABLE IF NOT EXISTS public.scorm_video_packages (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    processed_module_id uuid NOT NULL REFERENCES public.processed_modules(processed_module_id),
    package_version integer NOT NULL DEFAULT 1,
    scorm_version text NOT NULL DEFAULT '1.2',
    package_url text,
    manifest jsonb NOT NULL DEFAULT '{}'::jsonb,
    avatar_mode text NOT NULL DEFAULT 'template_avatar',
    status text NOT NULL DEFAULT 'pending',
    generated_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(processed_module_id, package_version)
);

ALTER TABLE public.processed_modules
ADD COLUMN IF NOT EXISTS scorm_package_id uuid,
ADD COLUMN IF NOT EXISTS scorm_package_url text,
ADD COLUMN IF NOT EXISTS scorm_status text,
ADD COLUMN IF NOT EXISTS scorm_generated_at timestamptz;

CREATE INDEX IF NOT EXISTS scorm_video_packages_module_idx
    ON public.scorm_video_packages(processed_module_id, package_version DESC);

ALTER TABLE public.scorm_video_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.scorm_video_packages ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS scorm_video_jobs_select ON public.scorm_video_jobs;
CREATE POLICY scorm_video_jobs_select ON public.scorm_video_jobs
    FOR SELECT TO public
    USING (processed_module_id IS NOT NULL AND can_access_processed_module(processed_module_id));

DROP POLICY IF EXISTS scorm_video_packages_select ON public.scorm_video_packages;
CREATE POLICY scorm_video_packages_select ON public.scorm_video_packages
    FOR SELECT TO public
    USING (processed_module_id IS NOT NULL AND can_access_processed_module(processed_module_id));

-- Service-role writes are used by the backend pipeline; no client write policy
-- is intentionally exposed for generated packages.
