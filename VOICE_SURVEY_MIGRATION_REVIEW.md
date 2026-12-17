# Voice Survey Management — DEV Migration Review

> **Execution Status:** **NO SQL WAS EXECUTED.** All four migration files were generated for **Development (`tdfbbeeviegrzapznyfr`) ONLY** and must be reviewed and applied manually. Production (`fmkikkebrxyzjsffqgex`) was not accessed or modified.

---

## 1. Summary of New Database Objects

1. `public.voiceagent_survey_batches` ([20261214_01_voice_survey_batches.sql](file:///Users/khwaish/Desktop/Lucid/Backend/migrations/20261214_01_voice_survey_batches.sql)) — Tracks department-wise, manual-bulk, and Excel/CSV-uploaded calling batches, validation counts, and `invalid_rows JSONB`.
2. `public.voiceagent_webhook_events` ([20261214_02_voice_webhook_events.sql](file:///Users/khwaish/Desktop/Lucid/Backend/migrations/20261214_02_voice_webhook_events.sql)) — Restrictive, idempotent webhook inbox for Sarvam deliveries (`Sarvam-Signature` / `Sarvam-Timestamp` verification, retry queue, and unmatched-event quarantine).
3. `public.voiceagent_call_executions` ([20261214_03_voice_call_executions.sql](file:///Users/khwaish/Desktop/Lucid/Backend/migrations/20261214_03_voice_call_executions.sql)) — Unified call execution, retry-attempt history (`parent_execution_id`, `is_latest_attempt`), transcripts, `output_agent_variables JSONB`, and private recording paths for individual, department, and Excel calls.
4. `storage.buckets` (`voice-recordings`) & `storage.objects` policies ([20261214_04_voice_recordings_storage_policies.sql](file:///Users/khwaish/Desktop/Lucid/Backend/migrations/20261214_04_voice_recordings_storage_policies.sql)) — Private audio bucket (`public = false`) restricted to super admins / company admins (and `service_role` signed URLs).

---

## 2. Foreign Key Relationships (`VERIFIED` against repo definitions)

| Table | Column | References | On Delete |
|---|---|---|---|
| `voiceagent_survey_batches` | `company_id` | `public.companies(company_id)` | `CASCADE` |
| `voiceagent_survey_batches` | `outbound_campaign_id` | `public.outbound_campaigns(id)` | `RESTRICT` |
| `voiceagent_survey_batches` | `created_by_user_id` | `public.users(user_id)` | `SET NULL` |
| `voiceagent_survey_batches` | `department_id` | `public.function(function_id)` | `SET NULL` |
| `voiceagent_webhook_events` | `company_id` | `public.companies(company_id)` | `SET NULL` |
| `voiceagent_call_executions` | `company_id` | `public.companies(company_id)` | `CASCADE` |
| `voiceagent_call_executions` | `outbound_campaign_id` | `public.outbound_campaigns(id)` | `SET NULL` |
| `voiceagent_call_executions` | `batch_id` | `public.voiceagent_survey_batches(id)` | `SET NULL` |
| `voiceagent_call_executions` | `employee_user_id` | `public.users(user_id)` | `SET NULL` |
| `voiceagent_call_executions` | `department_id` | `public.function(function_id)` | `SET NULL` |
| `voiceagent_call_executions` | `initiated_by_user_id` | `public.users(user_id)` | `SET NULL` |
| `voiceagent_call_executions` | `parent_execution_id` | `public.voiceagent_call_executions(id)` | `SET NULL` |
| `voiceagent_call_executions` | `webhook_event_id` | `public.voiceagent_webhook_events(id)` | `SET NULL` |

---

## 3. Index & Constraint Explanations

- **`voiceagent_survey_batches`:** Indexes on `(company_id, created_at DESC)`, `(outbound_campaign_id)`, `(created_by_user_id, created_at DESC)`, and `(company_id, department_id)` support manager batch history and company dashboards.
- **`voiceagent_webhook_events`:** `UNIQUE (provider, idempotency_key)` deduplicates exact retries; `(processing_status, received_at ASC)` feeds the ARQ worker; partial indexes on `attempt_id` and `interaction_id` speed up troubleshooting.
- **`voiceagent_call_executions`:**
  - `UNIQUE (user_identifier, retry_attempt)` guarantees one row per `(logical_call, attempt_number)`.
  - Partial unique index `uq_voiceagent_call_executions_latest_per_call ON (user_identifier) WHERE is_latest_attempt = true` guarantees at most **one** latest row per logical call at the database level.
  - Partial unique indexes on `attempt_id` and `interaction_id` prevent duplicate upstream records.
  - Analytics indexes on `(company_id, is_latest_attempt, created_at DESC)` and `(company_id, department_id, is_latest_attempt, created_at DESC)` power company- and department-level reporting.

---

## 4. RLS Policy Explanation by Role

All RLS policies use Lucid's verified helper functions from `Backend/migrations/20260909_harden_rls_security_functions.sql` (`is_super_admin()`, `is_company_admin(uuid)`, `can_access_company(uuid)`, `current_app_user_id()`):

- **Super Admin / Developer:** Full access via `public.is_super_admin()` across all 3 tables (and sole authenticated access to `voiceagent_webhook_events` raw payloads).
- **Company Admin:** Full company-scoped access via `public.is_company_admin(company_id)` on `voiceagent_survey_batches` and `voiceagent_call_executions`; **no** direct access to raw `voiceagent_webhook_events`.
- **Manager:**
  - On `voiceagent_survey_batches`: can read/create/update only batches they created (`created_by_user_id = current_app_user_id()`) within their company (`can_access_company(company_id)`).
  - On `voiceagent_call_executions`: can read only calls they initiated (`initiated_by_user_id = current_app_user_id()`), calls for their direct reports (`users.manager_id = current_app_user_id()`), or calls in departments where they hold an active, non-expired `DEPARTMENT`-scoped role in `user_role_assignments`.
  - **Backend prerequisite:** `check_user_permission()` (`Backend/utils/db/permissions.py:101-140`) currently ignores `scope_type`, `scope_id`, and `expires_at`; backend routes must enforce manager/department scope explicitly rather than relying on `check_user_permission(user_id, "manager")` alone.
- **Employee:** Can read only their own `voiceagent_call_executions` (`employee_user_id = current_app_user_id()`); cannot read batches or other employees' health survey responses.
- **Service Role (`supabase_admin`):** Used by the webhook endpoint, ARQ worker, and signed-URL generator (bypasses RLS).

---

## 5. Storage Access Policy Explanation (`voice-recordings`)

- Bucket `voice-recordings` is created with `public = false`, `ON CONFLICT (id) DO NOTHING` (never overwrites existing config), 50 MB limit, and audio-only MIME types.
- Object path convention: `{company_id}/{execution_id}/{interaction_id}.wav`.
- Direct `storage.objects` `SELECT` is restricted to `is_super_admin()` or `is_company_admin(company_id)` (matching folder segment `[1]` as a validated UUID).
- Direct `storage.objects` `INSERT` and `DELETE` are restricted to `is_super_admin()` (and `service_role` workers) so end users/company admins cannot upload forged files or delete health compliance recordings.
- Authorized managers and employees never receive raw bucket paths or public URLs; the backend (`service_role`) verifies execution-level authorization first and mints a short-lived signed URL.

---

## 6. Webhook Idempotency & Atomic Claiming Design

- Sarvam's `OutboundWebhookPayload` (`sarvam://schemas/webhook-payload`) does **not** include a separate top-level `event_id`; the same `attempt_id` could receive multiple status updates over its lifecycle.
- `voiceagent_webhook_events` supports both `provider_event_id` (`UNIQUE (provider, provider_event_id) WHERE provider_event_id IS NOT NULL`, used if Sarvam supplies a delivery/event header) and `idempotency_key` (`UNIQUE (provider, idempotency_key)` computed as `f"sarvam:{event_type}:{attempt_id or interaction_id}:{sha256(raw_body)[:16]}"`) so exact duplicate retries are dropped while legitimate subsequent updates for the same `attempt_id` are preserved.
- **Invalid Signatures & Malformed Payloads:** Rejected at the HTTP edge (`401`/`400`); if quarantined for audit, stored with `processing_status = 'invalid_signature'` and redacted `payload`.
- **Atomic ARQ Claiming:** Workers claim events using `idx_voiceagent_webhook_events_claimable` and `FOR UPDATE SKIP LOCKED` (`UPDATE ... SET processing_status = 'processing', claimed_at = now(), claimed_by = $worker_id WHERE id = (SELECT id FROM public.voiceagent_webhook_events WHERE processing_status IN ('pending','unmatched') ORDER BY received_at ASC LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *`).
- **Sensitive Raw Payload Minimization:** `payload` is nullable so the ARQ worker can scrub/nullify raw PII after persisting normalized fields into `voiceagent_call_executions`.

---

## 7. Retry & Latest-Attempt Consistency Strategy

- Every Sarvam attempt (`retry_attempt = 0, 1, 2...`) is stored as its own row in `voiceagent_call_executions` linked via `parent_execution_id` to the `retry_attempt = 0` row.
- `uq_voiceagent_call_executions_latest_per_call` (`UNIQUE (user_identifier) WHERE is_latest_attempt = true`) prevents concurrent ARQ workers from leaving two `is_latest_attempt = true` rows.
- **Required Backend Transactional Strategy:** Inside a DB transaction (or Postgres RPC), the ARQ worker must:
  1. Lock all rows for the logical call: `SELECT id, retry_attempt, is_latest_attempt FROM public.voiceagent_call_executions WHERE user_identifier = $1 FOR UPDATE;`
  2. Determine `max_retry` across locked rows.
  3. If `new_retry_attempt >= max_retry`: set `is_latest_attempt = false` on any existing `is_latest_attempt = true` row with `retry_attempt < new_retry_attempt`, then `INSERT ... ON CONFLICT (user_identifier, retry_attempt) DO UPDATE` with `is_latest_attempt = true`.
  4. If `new_retry_attempt < max_retry` (out-of-order older retry): upsert with `is_latest_attempt = false`.

---

## 8. Historical Department Snapshot Strategy

- `public.users.function_id` is an in-place nullable column with no history table (`Backend/utils/db/users_db.py:102`).
- `voiceagent_call_executions` snapshots both `department_id` (`UUID`, `ON DELETE SET NULL`) and `department_name_snapshot` (`TEXT`) at call initiation time.
- Future changes to `users.function_id` or deletion of a `function` row will **not** alter historical department-level survey analytics.

---

## 9. Unresolved Dependencies & Assumptions

1. **Static Review Only:** SQL has **not** been executed against Dev (`tdfbbeeviegrzapznyfr`) or Prod (`fmkikkebrxyzjsffqgex`).
2. **Existing Table Prerequisites (`VERIFIED` in Dev, `UNVERIFIED` in Prod):** Assumes `public.companies(company_id)`, `public.function(function_id)`, `public.users(user_id, company_id, manager_id)`, `public.outbound_campaigns(id)`, `public.user_role_assignments`, `public.roles`, and the RLS helper functions from `20260909_harden_rls_security_functions.sql` exist in the target DEV database.
3. **Python Permission Scope:** `check_user_permission()` (`Backend/utils/db/permissions.py`) must be updated in a future backend phase to respect `scope_type`, `scope_id`, and `expires_at`.

---

## 10. Recommended Manual Execution Order (DEV ONLY)

1. `Backend/migrations/20261214_01_voice_survey_batches.sql`
2. `Backend/migrations/20261214_02_voice_webhook_events.sql`
3. `Backend/migrations/20261214_03_voice_call_executions.sql`
4. `Backend/migrations/20261214_04_voice_recordings_storage_policies.sql`

---

## 11. Rollback SQL (Newly Created Objects Only — Do Not Auto-Execute)

```sql
BEGIN;

-- 4. Storage policies & bucket (only if bucket is empty)
DROP POLICY IF EXISTS "Voice Recordings Admin Delete Policy" ON storage.objects;
DROP POLICY IF EXISTS "Voice Recordings Admin Write Policy" ON storage.objects;
DROP POLICY IF EXISTS "Voice Recordings Admin Read Policy" ON storage.objects;
DELETE FROM storage.buckets WHERE id = 'voice-recordings';

-- 3. Call executions
DROP TRIGGER IF EXISTS trg_voiceagent_call_executions_updated_at ON public.voiceagent_call_executions;
DROP FUNCTION IF EXISTS public.set_voiceagent_call_executions_updated_at();
DROP TABLE IF EXISTS public.voiceagent_call_executions;

-- 2. Webhook events
DROP TABLE IF EXISTS public.voiceagent_webhook_events;

-- 1. Survey batches
DROP TRIGGER IF EXISTS trg_validate_voiceagent_survey_batch_integrity ON public.voiceagent_survey_batches;
DROP FUNCTION IF EXISTS public.validate_voiceagent_survey_batch_integrity();
DROP TRIGGER IF EXISTS trg_voiceagent_survey_batches_updated_at ON public.voiceagent_survey_batches;
DROP FUNCTION IF EXISTS public.set_voiceagent_survey_batches_updated_at();
DROP TABLE IF EXISTS public.voiceagent_survey_batches;

NOTIFY pgrst, 'reload schema';

COMMIT;
```
