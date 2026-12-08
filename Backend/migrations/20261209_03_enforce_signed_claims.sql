-- =============================================================================
-- 20261209_03  CUTOVER: stop trusting raw x-user-id / x-company-id headers  (audit finding D-01)
--
-- DO NOT APPLY until ALL of the following are true:
--   [ ] 20261209_01 is applied and the Vault secret `lucid_claims_<kid>` exists.
--   [ ] The backend with signed-claims support is deployed with SUPABASE_CLAIMS_SECRET / _KID set,
--       in EVERY running environment (web API, workers, ARQ worker, anything that builds a user-scoped
--       Supabase client).
--   [ ] Backend logs (stderr) show NO "database access with an UNVERIFIED identity" warnings for traffic
--       you want to keep. Those are requests that reached the database on a bare X-User-ID header (the
--       optional-auth / legacy fallback). After this cutover they are rejected by design; fix or retire
--       those callers first (see the audit note on get_request_auth_optional).
--   [ ] A smoke test with a normal user shows roleplay, dashboard and notifications still load.
--   [ ] Any other client that talks to Supabase with the anon key + x-user-id headers has been
--       identified and moved (none was found in the web or mobile code at the time of writing).
--
-- ROLLBACK (instant, one statement):
--   update private.claim_settings set accept_unsigned_headers = true, updated_at = now();
-- =============================================================================

update private.claim_settings
   set accept_unsigned_headers = false,
       updated_at = now();
