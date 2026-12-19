-- Content Library: access-gated share links (file / bundle of files / whole folder).
-- A link never expires. Opening it requires login; access is decided at open time by
-- company + folder function access (Backend/routes/content_library.py).
-- target_key makes "same person shares same target again" reuse the existing link.

CREATE TABLE IF NOT EXISTS public.content_library_share_links (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    token       TEXT NOT NULL UNIQUE,
    company_id  UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    link_type   TEXT NOT NULL CHECK (link_type IN ('file', 'bundle', 'folder')),
    category_id UUID NULL REFERENCES public.content_categories(id) ON DELETE CASCADE,
    item_ids    UUID[] NULL,
    target_key  TEXT NOT NULL,
    created_by  UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    CONSTRAINT content_library_share_links_target_chk CHECK (
        (link_type = 'folder' AND category_id IS NOT NULL)
        OR (link_type IN ('file', 'bundle') AND item_ids IS NOT NULL AND cardinality(item_ids) > 0)
    ),
    CONSTRAINT content_library_share_links_creator_target_uniq UNIQUE (created_by, target_key)
);

CREATE INDEX IF NOT EXISTS idx_content_library_share_links_company
    ON public.content_library_share_links (company_id);
CREATE INDEX IF NOT EXISTS idx_content_library_share_links_category
    ON public.content_library_share_links (category_id) WHERE category_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_content_library_share_links_item_ids
    ON public.content_library_share_links USING GIN (item_ids);

ALTER TABLE public.content_library_share_links ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS rls_content_library_share_links_select ON public.content_library_share_links;
CREATE POLICY rls_content_library_share_links_select ON public.content_library_share_links
    AS PERMISSIVE FOR SELECT TO public USING (can_access_company(company_id));

-- No write policy on purpose: only the backend (service-role client, bypasses RLS) creates links,
-- after its access checks. Direct client writes are denied.
