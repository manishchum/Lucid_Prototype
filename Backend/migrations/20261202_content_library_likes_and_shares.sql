-- Content Library Likes & Shares tables
CREATE TABLE IF NOT EXISTS public.content_library_likes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id UUID NOT NULL REFERENCES public.content_library_items(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    company_id UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (item_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_content_library_likes_item_id ON public.content_library_likes(item_id);
CREATE INDEX IF NOT EXISTS idx_content_library_likes_company_id ON public.content_library_likes(company_id);

CREATE TABLE IF NOT EXISTS public.content_library_shares (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    item_id UUID NOT NULL REFERENCES public.content_library_items(id) ON DELETE CASCADE,
    shared_by UUID NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
    shared_with_user_id UUID REFERENCES public.users(user_id) ON DELETE SET NULL,
    share_channel TEXT NOT NULL DEFAULT 'copy_link',
    note TEXT,
    company_id UUID NOT NULL REFERENCES public.companies(company_id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_content_library_shares_item_id ON public.content_library_shares(item_id);
CREATE INDEX IF NOT EXISTS idx_content_library_shares_company_id ON public.content_library_shares(company_id);
