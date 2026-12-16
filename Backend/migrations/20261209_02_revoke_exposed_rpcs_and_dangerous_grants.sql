-- =============================================================================
-- 20261209_02  Remove anon/authenticated access that nothing legitimate uses
--              (audit findings D-02, D-03)
--
-- Verified before writing this file (repo + live project):
--   * Every backend caller of the functions below uses the SERVICE client (supabase_admin /
--     get_service_supabase_client), never the anon/user-scoped one.
--   * Neither the web app nor the mobile app calls any of them (web only calls log_error_dedupe through
--     its service client).
--   * The audit/error log tables are only written by the backend or by the web app's service client.
-- Service role is unaffected by REVOKE ... FROM anon/authenticated/public.
--
-- NOT revoked on purpose: functions that RLS policies call while evaluating a request
-- (can_access_company, can_access_user, can_access_processed_module, can_access_training_module,
--  company_id_for_*, current_app_user_id, current_app_company_id, is_company_admin, is_super_admin).
-- Those need EXECUTE for anon/authenticated; with 20261209_01 they only resolve a real identity when it
-- is signed.
--
-- Safe to apply independently of 20261209_01. Idempotent.
-- =============================================================================

-- ---- D-03: SECURITY DEFINER functions that were callable by anyone with the anon key -----------------
revoke all on function public.execute_coach_sql_query(uuid, text, text[], boolean, text[]) from public, anon, authenticated;
revoke all on function public.match_coach_document_chunks(vector, uuid, text[], boolean, text[], uuid[], integer, double precision) from public, anon, authenticated;
revoke all on function public.match_processed_module_chunks(vector, text, integer, double precision) from public, anon, authenticated;
revoke all on function public.match_sprint_module_chunks(vector, text, integer, double precision) from public, anon, authenticated;

revoke all on function public.get_company_completion_stats(uuid) from public, anon, authenticated;
revoke all on function public.get_company_leaderboard_precomputed(uuid) from public, anon, authenticated;
revoke all on function public.get_company_static_dashboard_data(uuid) from public, anon, authenticated;
revoke all on function public.get_employee_dashboard_summary(uuid, uuid) from public, anon, authenticated;
revoke all on function public.get_user_dashboard_dynamic_data(uuid, uuid) from public, anon, authenticated;
revoke all on function public.get_user_assigned_tasks_v2(uuid, uuid, boolean) from public, anon, authenticated;

revoke all on function public.get_notification_recipient_context_rpc(uuid, uuid) from public, anon, authenticated;
revoke all on function public.schedule_notification_job_rpc(uuid, character varying, jsonb, uuid, timestamp with time zone) from public, anon, authenticated;
revoke all on function public.schedule_bulk_notification_jobs_rpc(uuid[], character varying, jsonb, uuid, timestamp with time zone) from public, anon, authenticated;

-- OAuth token vault helpers (found exposed on lucid-dev). get_integration_tokens returns DECRYPTED provider
-- tokens: anyone holding the anon key could read a company's Google/other tokens. Every caller in the
-- backend uses supabase_admin (service role); the web and mobile apps never call them.
revoke all on function public.get_integration_tokens(uuid, text, uuid) from public, anon, authenticated;
revoke all on function public.store_integration_tokens(uuid, text, text, text, timestamp with time zone, uuid) from public, anon, authenticated;
revoke all on function public.delete_integration_tokens(uuid, text, uuid) from public, anon, authenticated;
revoke all on function public.get_google_drive_tokens(uuid) from public, anon, authenticated;
revoke all on function public.store_google_drive_tokens(uuid, text, text, timestamp with time zone) from public, anon, authenticated;
revoke all on function public.delete_google_drive_vault_tokens(uuid) from public, anon, authenticated;

-- trigger / maintenance functions (EXECUTE is not checked when a trigger fires, only when it is created)
revoke all on function public.cleanup_integration_vault_secrets() from public, anon, authenticated;
revoke all on function public.create_default_notification_preferences() from public, anon, authenticated;
revoke all on function public.fn_on_badge_unlocked() from public, anon, authenticated;
revoke all on function public.fn_on_drill_completed() from public, anon, authenticated;
revoke all on function public.sync_training_module_approval() from public, anon, authenticated;
revoke all on function public.rls_auto_enable() from public, anon, authenticated;

-- Future functions created in public must not be callable by default.
alter default privileges in schema public revoke execute on functions from public, anon, authenticated;

-- ---- D-02: table privileges nobody needs ----------------------------------------------------------------
-- PostgREST cannot TRUNCATE, and REFERENCES/TRIGGER are never needed by API roles.
revoke truncate, references, trigger on all tables in schema public from anon, authenticated;

-- ---- D-02: audit and error logs were forgeable by anyone (INSERT ... WITH CHECK true) --------------
-- Backend and the web app's service client write these tables with the service role, which bypasses RLS.
drop policy if exists authenticated_insert_audit_logs on public.audit_logs;
drop policy if exists rls_error_logs_insert on public.error_logs;
revoke insert, update, delete on public.audit_logs from anon, authenticated;   -- audit trail is append-only by the service
revoke insert on public.error_logs from anon;
