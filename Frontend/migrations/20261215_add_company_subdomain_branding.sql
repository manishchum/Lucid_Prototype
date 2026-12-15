-- Migration: Add subdomain column to public.companies and public branding lookup RPC
-- Supports multi-tenant branding on / and /login before authentication.

BEGIN;

ALTER TABLE public.companies
  ADD COLUMN IF NOT EXISTS subdomain TEXT;

DO $$
BEGIN
  IF NOT EXISTS (
    SELECT 1
    FROM pg_constraint
    WHERE conname = 'chk_companies_subdomain_format'
      AND conrelid = 'public.companies'::regclass
  ) THEN
    ALTER TABLE public.companies
      ADD CONSTRAINT chk_companies_subdomain_format
      CHECK (
        subdomain IS NULL
        OR (
          subdomain ~ '^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$'
          AND subdomain NOT IN ('lucid', 'www')
        )
      );
  END IF;
END $$;

CREATE UNIQUE INDEX IF NOT EXISTS idx_companies_subdomain_lower
  ON public.companies (LOWER(subdomain))
  WHERE subdomain IS NOT NULL;

-- Backfill existing EY tenant if present (guard against duplicate dev rows)
UPDATE public.companies
SET subdomain = 'ey'
WHERE company_id = (
  SELECT c.company_id
  FROM public.companies c
  WHERE LOWER(c.name) = 'ey'
    AND c.subdomain IS NULL
  ORDER BY c.company_id
  LIMIT 1
)
AND NOT EXISTS (
  SELECT 1 FROM public.companies WHERE LOWER(subdomain) = 'ey'
);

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
GRANT EXECUTE ON FUNCTION public.get_company_branding_by_subdomain(text) TO anon, authenticated, service_role;

COMMIT;
