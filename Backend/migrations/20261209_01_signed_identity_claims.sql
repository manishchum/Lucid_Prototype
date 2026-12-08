-- =============================================================================
-- 20261209_01  Signed identity claims for row-level security  (audit finding D-01)
--
-- PROBLEM
--   public.current_app_user_id() / current_app_company_id() trust the raw request headers
--   `x-user-id` and `x-company-id`. The anon key ships in the browser, so anyone holding it can send
--   those headers and read or write another user's / company's rows through PostgREST.
--
-- FIX
--   The backend signs the identity it has already verified (Firebase token -> user_id, company_id)
--   and sends it in ONE header:   x-lucid-claims: v1.<kid>.<user_id>.<company_id>.<exp>.<sig>
--       sig = base64url( HMAC-SHA256( secret(kid), "v1.<kid>.<user_id>.<company_id>.<exp>" ) )  (no padding)
--   The functions below only accept an identity whose signature verifies against a secret stored in
--   Supabase Vault (never in this repo) and whose expiry has not passed.
--
-- SAFE ROLLOUT (no outage)
--   1. Apply THIS file. `private.claim_settings.accept_unsigned_headers` is TRUE, so the old raw
--      headers still work and nothing changes for running clients.
--   2. Create the signing secret (see the runbook at the bottom) and set SUPABASE_CLAIMS_SECRET /
--      SUPABASE_CLAIMS_KID on the backend, deploy the backend (it starts sending signed claims).
--   3. Verify in staging/production that requests work with the signed header.
--   4. Apply 20261209_03_enforce_signed_claims.sql (flips the flag): raw headers stop working and the
--      spoofing hole is closed. Roll back by setting the flag back to true (one UPDATE).
--
-- This file creates structure only. It contains NO secret.
-- =============================================================================

create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

create table if not exists private.claim_settings (
    id                       boolean primary key default true check (id),   -- single-row table
    accept_unsigned_headers  boolean not null default true,
    updated_at               timestamptz not null default now()
);
insert into private.claim_settings (id) values (true) on conflict (id) do nothing;
revoke all on private.claim_settings from public, anon, authenticated;

-- -----------------------------------------------------------------------------
-- Verifies the x-lucid-claims header. Returns NULLs for anything missing, malformed, expired, signed
-- with an unknown key or carrying a wrong signature. Never raises.
-- Signing secrets live in Supabase Vault under the name  lucid_claims_<kid>.
-- -----------------------------------------------------------------------------
create or replace function private.verified_claims(out user_id uuid, out company_id uuid)
language plpgsql
stable
security definer
set search_path = pg_catalog, extensions, vault
as $$
declare
    v_headers  text;
    v_raw      text;
    v_parts    text[];
    v_kid      text;
    v_exp      bigint;
    v_secret   text;
    v_expected text;
    v_now      bigint := extract(epoch from now())::bigint;
begin
    begin
        v_headers := current_setting('request.headers', true);
        if v_headers is null or v_headers = '' or left(v_headers, 1) <> '{' then
            return;
        end if;
        v_raw := (v_headers::json) ->> 'x-lucid-claims';
        if v_raw is null or v_raw = '' then
            return;
        end if;

        v_parts := string_to_array(v_raw, '.');
        if array_length(v_parts, 1) <> 6 or v_parts[1] <> 'v1' then
            return;
        end if;

        v_kid := v_parts[2];
        v_exp := v_parts[5]::bigint;
        -- expired, or an unreasonably long-lived token (cap: 1 day) -> reject
        if v_exp < v_now or v_exp > v_now + 86400 then
            return;
        end if;

        select s.decrypted_secret into v_secret
          from vault.decrypted_secrets s
         where s.name = 'lucid_claims_' || v_kid
         limit 1;
        if v_secret is null then
            return;
        end if;

        v_expected := translate(
            rtrim(encode(extensions.hmac(
                'v1.' || v_kid || '.' || v_parts[3] || '.' || v_parts[4] || '.' || v_parts[5],
                v_secret, 'sha256'), 'base64'), '='),
            '+/', '-_');

        -- compare digests of both values, not the raw strings
        if extensions.digest(v_expected, 'sha256') <> extensions.digest(v_parts[6], 'sha256') then
            return;
        end if;

        user_id    := v_parts[3]::uuid;
        company_id := nullif(v_parts[4], '')::uuid;
    exception when others then
        user_id := null;
        company_id := null;
    end;
end;
$$;
revoke all on function private.verified_claims() from public, anon, authenticated;

-- -----------------------------------------------------------------------------
-- current_app_user_id(): auth.uid()  ->  VERIFIED claims  ->  [legacy raw header, only while the
-- transition flag is on]  ->  email from a verified Supabase JWT. Signature unchanged.
-- -----------------------------------------------------------------------------
create or replace function public.current_app_user_id()
returns uuid
language plpgsql
stable
security definer
set search_path to 'public'
as $$
declare
  v_headers  text;
  v_user_id  text;
  v_email    text;
  v_resolved uuid;
  v_claim_user uuid;
  v_accept_unsigned boolean;
begin
  -- 1. real Supabase auth session
  begin
    v_resolved := auth.uid();
    if v_resolved is not null then
      return v_resolved;
    end if;
  exception when others then
    null;
  end;

  -- 2. identity signed by the backend
  select c.user_id into v_claim_user from private.verified_claims() c;
  if v_claim_user is not null then
    return v_claim_user;
  end if;

  -- 3. legacy unsigned header: spoofable, accepted only during the transition
  select s.accept_unsigned_headers into v_accept_unsigned from private.claim_settings s limit 1;
  if coalesce(v_accept_unsigned, true) then
    begin
      v_headers := current_setting('request.headers', true);
      if v_headers is not null and v_headers <> '' and v_headers like '{%' then
        v_user_id := coalesce(
          v_headers::json ->> 'x-user-id',
          v_headers::json ->> 'X-User-ID'
        );
        if v_user_id is not null and v_user_id <> '' then
          return v_user_id::uuid;
        end if;
      end if;
    exception when others then
      null;
    end;
  end if;

  -- 4. email from a (signature-verified by PostgREST) Supabase JWT
  begin
    v_email := auth.jwt() ->> 'email';
    if v_email is not null and v_email <> '' then
      select u.user_id into v_resolved
        from public.users u
       where lower(u.email) = lower(v_email)
       limit 1;
      if v_resolved is not null then
        return v_resolved;
      end if;
    end if;
  exception when others then
    null;
  end;

  return null;
end;
$$;

-- -----------------------------------------------------------------------------
-- current_app_company_id(): verified claim -> [legacy raw header during transition] -> the user's
-- own company. Once enforcement is on, a caller can never name a company they were not signed for.
-- -----------------------------------------------------------------------------
create or replace function public.current_app_company_id()
returns uuid
language plpgsql
stable
security definer
set search_path to 'public'
as $$
declare
  v_headers  text;
  v_comp_id  text;
  v_user_id  uuid;
  v_resolved uuid;
  v_claim_company uuid;
  v_accept_unsigned boolean;
begin
  -- 1. company signed by the backend
  select c.company_id into v_claim_company from private.verified_claims() c;
  if v_claim_company is not null then
    return v_claim_company;
  end if;

  -- 2. legacy unsigned header: spoofable, accepted only during the transition
  select s.accept_unsigned_headers into v_accept_unsigned from private.claim_settings s limit 1;
  if coalesce(v_accept_unsigned, true) then
    begin
      v_headers := current_setting('request.headers', true);
      if v_headers is not null and v_headers <> '' and v_headers like '{%' then
        v_comp_id := coalesce(
          v_headers::json ->> 'x-company-id',
          v_headers::json ->> 'X-Company-ID'
        );
        if v_comp_id is not null and v_comp_id <> '' then
          return v_comp_id::uuid;
        end if;
      end if;
    exception when others then
      null;
    end;
  end if;

  -- 3. fall back to the current (authenticated) user's company
  v_user_id := public.current_app_user_id();
  if v_user_id is not null then
    select u.company_id into v_resolved
      from public.users u
     where u.user_id = v_user_id
     limit 1;
    return v_resolved;
  end if;

  return null;
end;
$$;

-- =============================================================================
-- RUNBOOK (run by an operator, NOT part of the migration; the secret never enters git)
--
--   1. Generate a random secret (>= 32 bytes), e.g.:   openssl rand -base64 48
--   2. In the Supabase SQL editor:
--        select vault.create_secret('<the secret>', 'lucid_claims_k1', 'backend identity signing key');
--   3. Backend environment:  SUPABASE_CLAIMS_KID=k1   SUPABASE_CLAIMS_SECRET=<the same secret>
--   4. Key rotation: create `lucid_claims_k2`, deploy the backend with KID=k2, later delete k1.
--      Both verify while both exist.
-- =============================================================================
