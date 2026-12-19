-- Content Library: restrict folders (content_categories) to specific user functions.
-- A folder with NO rows here is visible to everyone in the company (backward compatible).
-- A folder with one or more rows is visible only to users whose users.function_id is listed
-- (management roles always see every folder; enforced in Backend/routes/content_library.py).

CREATE TABLE IF NOT EXISTS public.content_category_functions (
    category_id UUID NOT NULL REFERENCES public.content_categories(id) ON DELETE CASCADE,
    function_id UUID NOT NULL REFERENCES public.function(function_id) ON DELETE CASCADE,
    company_id  UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (category_id, function_id)
);

CREATE INDEX IF NOT EXISTS idx_content_category_functions_company_function
    ON public.content_category_functions (company_id, function_id);

ALTER TABLE public.content_category_functions ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_content_category_functions_select ON public.content_category_functions;
CREATE POLICY rls_content_category_functions_select ON public.content_category_functions
    AS PERMISSIVE FOR SELECT TO public USING (can_access_company(company_id));

-- No write policy on purpose: only the backend (service-role client, which bypasses RLS)
-- may change folder access, after its manager-role check. Direct client writes are denied.
DROP POLICY IF EXISTS rls_content_category_functions_write ON public.content_category_functions;
