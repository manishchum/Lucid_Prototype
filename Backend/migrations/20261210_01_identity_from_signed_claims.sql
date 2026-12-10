-- =============================================================================
-- Phase 1 of the auth redesign: the database trusts the SIGNED token claims first.
--
-- With Supabase Third-Party Auth for Firebase enabled, PostgREST verifies the Firebase ID token signature and
-- exposes its claims through auth.jwt(). The backend sets these custom claims (utils/firebase_claims.py):
--     role = 'authenticated', app_user_id = users.user_id, app_company_id = users.company_id, app_cv
-- (NOT `user_id`: Firebase ID tokens already carry a standard `user_id` = firebase uid.)
--
-- current_app_user_id() order after this migration:
--   1. verified claim app_user_id  (only when the verified JWT role is 'authenticated')
--   2. auth.uid()                  (Supabase Auth users; none today)
--   3. raw x-user-id header        TRANSITION ONLY, removed in Phase 5; spoofable, so never preferred over 1
--   4. email from the verified JWT, ONLY when email_verified is true (was: any email)
-- current_app_company_id() order:
--   1. verified claim app_company_id   2. raw x-company-id header (TRANSITION ONLY)   3. the user's own company
--
-- Additive: requests without a JWT behave exactly as before. A request WITH a valid token now cannot be
-- redirected to another user/company by sending different headers.
--
-- ROLLBACK: re-apply the previous bodies (header first, then email) from 20260909_harden_rls_security_functions.sql
-- adjusted as in the "restore_original_current_app_identity_functions" migration applied on lucid-dev.
-- =============================================================================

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
  v_claim    text;
begin
  -- 1. identity signed by the backend into the verified Firebase token
  begin
    if coalesce(auth.jwt() ->> 'role', '') = 'authenticated' then
      v_claim := auth.jwt() ->> 'app_user_id';
      if v_claim is not null and v_claim <> '' then
        return v_claim::uuid;
      end if;
    end if;
  exception when others then
    null;
  end;

  -- 2. real Supabase auth session
  begin
    v_resolved := auth.uid();
    if v_resolved is not null then
      return v_resolved;
    end if;
  exception when others then
    null;
  end;

  -- 3. legacy raw header (TRANSITION ONLY)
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

  -- 4. email from a verified token, only when the provider says the email is verified
  begin
    v_email := auth.jwt() ->> 'email';
    if v_email is not null and v_email <> ''
       and lower(coalesce(auth.jwt() ->> 'email_verified', 'false')) = 'true' then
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
  v_claim    text;
begin
  -- 1. company signed by the backend into the verified Firebase token
  begin
    if coalesce(auth.jwt() ->> 'role', '') = 'authenticated' then
      v_claim := auth.jwt() ->> 'app_company_id';
      if v_claim is not null and v_claim <> '' then
        return v_claim::uuid;
      end if;
    end if;
  exception when others then
    null;
  end;

  -- 2. legacy raw header (TRANSITION ONLY)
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

  -- 3. the current user's own company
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
