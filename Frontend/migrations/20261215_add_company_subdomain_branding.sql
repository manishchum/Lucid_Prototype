-- Migration: Add subdomain column to public.companies and public branding lookup RPC
-- Supports multi-tenant branding on / and /login before authentication.

ALTER TABLE public.companies
  ADD COLUMN IF NOT EXISTS subdomain TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS idx_companies_subdomain_lower
  ON public.companies (LOWER(subdomain))
  WHERE subdomain IS NOT NULL;

-- Backfill existing EY tenant if present
UPDATE public.companies
SET subdomain = 'ey'
WHERE (LOWER(company_id) = 'ey' OR LOWER(name) = 'ey')
  AND subdomain IS NULL;

-- Public branding lookup RPC (bypasses RLS safely by returning only public branding fields)
CREATE OR REPLACE FUNCTION public.get_company_branding_by_subdomain(p_subdomain text)
RETURNS TABLE (
  company_id text,
  name text,
  company_logo text,
  subdomain text,
  domain text
)
LANGUAGE sql
STABLE
SECURITY DEFINER
SET search_path = public
AS $$
  SELECT
    c.company_id::text,
    c.name::text,
    c.company_logo::text,
    c.subdomain::text,
    c.domain::text
  FROM public.companies c
  WHERE c.subdomain IS NOT NULL
    AND LOWER(c.subdomain) = LOWER(TRIM(p_subdomain))
  LIMIT 1;
$$;

REVOKE ALL ON FUNCTION public.get_company_branding_by_subdomain(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.get_company_branding_by_subdomain(text) TO anon, authenticated;
