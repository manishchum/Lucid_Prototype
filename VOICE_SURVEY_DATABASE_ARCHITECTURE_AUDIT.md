# Lucid Voice Survey Management — Architecture Audit & Database Design

> **Mode:** Strict Read-Only Architecture Audit (`AGENTS.md` compliant — no SQL/migrations executed, no application code modified).  
> **Labels:** `VERIFIED` (observed in Lucid repo, Dev DB `tdfbbeeviegrzapznyfr`, or Sarvam API/MCP docs), `INFERRED` (derived from verified code), `PROPOSED` (recommended minimal design), `UNVERIFIED` (requires live DB/runtime check).

---

## Section 1 — Existing Architecture (`VERIFIED`)

- **Core Entrypoint & Auth:**
  - `Backend/main.py` (`supabase_auth_context_middleware` at `:180-242`) verifies Firebase JWTs and sets `ContextVar` for RLS-enforced `supabase` (`ContextAwareSupabaseProxy`, `Backend/utils/supabase_client.py`).
  - `Backend/utils/auth.py`: `get_request_auth_required` (`:441`), `get_effective_company_id` (`:588`), `require_company_admin` (`:652`), `require_addon("voice_agent")` (`:686`).
  - `Backend/utils/db/permissions.py`: `check_user_permission` (`:37-143`).
- **Existing Voice & Sarvam Modules:**
  - **Routers:** `Backend/routes/voice_campaigns.py`, `Backend/routes/voice_agents.py`, `Backend/routes/voice_access.py`, `Backend/routes/voice_experience.py`, `Backend/routes/voice_operations.py`.
  - **Services:** `Backend/services/voice/sarvam_service.py` (`SarvamService`), `voice_service.py` (`VoiceService`), `voice_access_service.py` (`VoiceAccessService`), `voice_experience_service.py` (`VoiceExperienceService`), `voice_operations_service.py` (`VoiceOperationsService`), `sanitizer.py`, `schemas.py`.
  - **Empty Shells:** `Backend/routes/voice_evaluation/` and `Backend/services/voice_evaluation/` contain `0` `.py` files.
- **Role-Play Module:** `Backend/roleplay/route.py`, `gemini_live_pipeline.py`, `session_resume.py`, `Backend/utils/db/roleplay_db.py` (browser WebSocket audio only; no telephony).
- **Excel & Async Infrastructure:** `openpyxl` and `pandas` are installed in `Backend/requirements.txt` (`xlsx` in `Frontend/package.json`); Redis + ARQ (`Backend/utils/arq_client.py`, `Backend/workers/arq_worker.py`) are active for background jobs.
- **Sarvam HTML Doc Note (`UNVERIFIED`):** `Welcome to Sarvam AI API Reference Documentation _ Sarvam API Docs.html` is not present in the repository root; Sarvam contracts below are `VERIFIED` from `SarvamService` (`Backend/services/voice/sarvam_service.py`), `sarvam-voice-agents` MCP schemas/playbooks, and `docs.sarvam.ai`.

---

## Section 2 — Existing Database Inventory (`VERIFIED`)

| Table | Responsibility | Key Columns & Constraints | RLS & Backend Usage |
|---|---|---|---|
| `public.companies` | Multi-tenant companies | PK `company_id`, `name`, `subscription_addons`, `is_company_active` | RLS: `can_access_company(company_id)` |
| `public.function` / `sub_function` | Departments & sub-departments | PK `function_id`, `company_id`, `function_name` | RLS: `can_access_company(company_id)` |
| `public.users` | Employees & managers | PK `user_id`, FK `company_id`, `function_id` (in-place, no history), `sub_function_id`, `manager_id`, `phone`, `email`, `is_active` | RLS: `can_access_user` / `can_access_company` |
| `public.roles` / `user_role_assignments` | RBAC roles & scoped assignments | `user_id`, `role_id`, `scope_type` (`COMPANY\|DEPARTMENT\|TEAM\|PROJECT`), `scope_id`, `expires_at` | `permissions.py` + RLS `is_company_admin` |
| `public.outbound_campaigns` | Global Sarvam campaign catalogue | PK `id`, `sarvam_campaign_id`, `outbound_agent_id`, `is_global`, `catalog_status`, `company_id` (nullable) | `VoiceService`, `VoiceAccessService` |
| `public.outbound_agents` | Sarvam agent catalogue | PK `id`, `external_agent_id`, `agent_classification`, `campaign_associations` | `VoiceService` |
| `public.voice_agent_access` | Company & employee campaign access | `company_id`, `campaign_id`, `user_id`, `access_type` (`company\|employee`), `is_active`, `granted_by` | `VoiceAccessService` |
| `public.voice_agent_sync_logs` | Sarvam API & cohort audit log | `company_id NOT NULL`, `campaign_id`, `cohort_id`, `interaction_id`, `operation`, `transport`, `request_id`, `status`, `metadata` | `VoiceExperienceService` |
| `public.voice_agent_scenarios` | Campaign rubric & practice brief | `scenario_id`, `campaign_id` (UNIQUE), `evaluation_criteria JSONB` | `VoiceExperienceService` |
| `public.roleplay_sessions` / `roleplay_assessments` | Browser WS role-play & AI scores | `employee_id`, `session_id NOT NULL` | `Backend/roleplay/route.py` (not for phone calls) |

---

## Section 3 — Missing Capabilities

| Requirement | Existing Support | Missing Functionality | Proposed Solution |
|---|---|---|---|
| Campaign visibility & company assignment | `outbound_campaigns` + `voice_agent_access (access_type='company')` | Manager-scoped filtering & survey activity wrapper | Reuse `outbound_campaigns` + `voice_agent_access`; add `voice_survey_batches` for manager-initiated survey runs |
| Department-wise & individual employee selection | `users` (`function_id`, `manager_id`, `phone`) | Manager-scoped employee picker + call initiation | Query `users` filtered by `company_id`, `function_id`, and `manager_id` (for non-admin managers) |
| Bulk Excel upload, preview & validation | `openpyxl`/`pandas` in `requirements.txt` | Preview/validation endpoint, phone normalization, user matching, invalid-row error reporting, batch history | Stateless preview endpoint + `voice_survey_batches` (persisted on launch/upload) + `voice_call_executions` |
| Unified outbound calling (individual, dept, Excel) | `SarvamService.stream_cohort_users` + `place_phone_test_call` | `execute_campaign` uses wrong keys (`phone_number`/`name`), lacks 1,000-user chunking, and lacks execution rows | Fix keys to `user_phone_number` + `user_identifier`, chunk at `<= 1,000`, support Instant Outbound vs Cohort Stream |
| Signed webhook ingestion & idempotency | `POST /api/voice/webhooks/sarvam` (static token, sync) | Raw-body `Sarvam-Signature`/`Sarvam-Timestamp` (`whsec_...`), replay check, ARQ async, quarantine | Add `voice_webhook_events` + raw-body HMAC + ARQ `process_sarvam_webhook_event` |
| Call outcomes, transcripts, recordings, survey JSONB | `voice_agent_sync_logs` (audit log only, masks phone) | Attempt-level call & retry tracking, `output_agent_variables`, private audio storage | Add `voice_call_executions` + private `voice-recordings` bucket |

---

## Section 4 — Proposed Minimum Database Schema (`PROPOSED`)

Only **3 new tables** are required (reusing `companies`, `function`, `users`, `outbound_campaigns`, `outbound_agents`, `voice_agent_access`, `voice_agent_sync_logs`, and `voice_agent_scenarios`):

### 4.1 `public.voice_survey_batches`
- **Purpose:** Unified batch/upload header for department-wise calls and Excel uploads (stores upload filename, validation summary, `invalid_rows JSONB`, `cohort_id`s, and manager ownership). Individual 1-to-1 calls do **not** require a batch row (`batch_id` is nullable on `voice_call_executions`).
- **Columns:**
  - `id` (`UUID PK DEFAULT gen_random_uuid()`)
  - `company_id` (`UUID NOT NULL FK → companies(company_id) ON DELETE CASCADE`)
  - `outbound_campaign_id` (`UUID NOT NULL FK → outbound_campaigns(id) ON DELETE RESTRICT`)
  - `created_by_user_id` (`UUID NULL FK → users(user_id) ON DELETE SET NULL`)
  - `source_type` (`TEXT NOT NULL CHECK (source_type IN ('department','excel_upload','manual_bulk'))`)
  - `department_id` (`UUID NULL FK → function(function_id) ON DELETE SET NULL`) — upload-wide / selected department
  - `batch_name` (`TEXT NOT NULL`)
  - `original_filename` (`TEXT NULL`)
  - `total_rows` (`INT NOT NULL DEFAULT 0`), `valid_rows` (`INT NOT NULL DEFAULT 0`), `invalid_rows_count` (`INT NOT NULL DEFAULT 0`)
  - `invalid_rows` (`JSONB NOT NULL DEFAULT '[]'::jsonb`) — retains rejected Excel rows + error reasons
  - `status` (`TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','submitted','partially_failed','completed','failed'))`)
  - `created_at` (`TIMESTAMPTZ NOT NULL DEFAULT now()`), `updated_at` (`TIMESTAMPTZ NOT NULL DEFAULT now()`)
- **Indexes:** `(company_id, created_at DESC)`, `(outbound_campaign_id)`.
- **RLS:** `SELECT` via `is_company_admin(company_id) OR is_super_admin() OR created_by_user_id = current_app_user_id()`; `INSERT/UPDATE` via `is_company_admin(company_id) OR is_super_admin() OR created_by_user_id = current_app_user_id()`.

### 4.2 `public.voice_webhook_events`
- **Purpose:** Signed webhook inbox, replay/idempotency deduplication, and quarantine for unmatched/failed deliveries before company/user resolution.
- **Columns:**
  - `id` (`UUID PK DEFAULT gen_random_uuid()`)
  - `provider` (`TEXT NOT NULL DEFAULT 'sarvam'`)
  - `event_type` (`TEXT NOT NULL CHECK (event_type IN ('outbound_attempt','inbound_call','unknown'))`)
  - `idempotency_key` (`TEXT NOT NULL`) — e.g. `sarvam:attempt:{attempt_id}`
  - `sarvam_campaign_id` (`TEXT NULL`), `cohort_id` (`TEXT NULL`), `attempt_id` (`TEXT NULL`), `interaction_id` (`TEXT NULL`)
  - `company_id` (`UUID NULL FK → companies(company_id) ON DELETE SET NULL`)
  - `signature_verified` (`BOOLEAN NOT NULL DEFAULT false`)
  - `delivery_timestamp` (`TIMESTAMPTZ NULL`)
  - `processing_status` (`TEXT NOT NULL DEFAULT 'pending' CHECK (processing_status IN ('pending','processed','unmatched','failed','invalid_signature'))`)
  - `retry_count` (`INT NOT NULL DEFAULT 0`) — ARQ recovery attempts for `unmatched`/`failed` events
  - `payload` (`JSONB NOT NULL`), `error_message` (`TEXT NULL`)
  - `received_at` (`TIMESTAMPTZ NOT NULL DEFAULT now()`), `processed_at` (`TIMESTAMPTZ NULL`)
- **Unique & Indexes:** `UNIQUE (provider, idempotency_key)`, `(processing_status, received_at)`, `(attempt_id) WHERE attempt_id IS NOT NULL`.
- **RLS:** Enabled with `is_super_admin()` only (`service_role` writes/reads; raw PII never exposed to company users).

### 4.3 `public.voice_call_executions`
- **Purpose:** Unified call execution, retry-attempt history, and health survey response (`JSONB`) table for individual, department-wise, and Excel-uploaded calls.
- **Columns:**
  - `id` (`UUID PK DEFAULT gen_random_uuid()`)
  - `company_id` (`UUID NOT NULL FK → companies(company_id) ON DELETE CASCADE`)
  - `outbound_campaign_id` (`UUID NULL FK → outbound_campaigns(id) ON DELETE SET NULL`) — preserves historical records if campaign is disabled
  - `sarvam_campaign_id` (`TEXT NULL`) — `NULL` for instant 1-to-1 `/outbounds/v1/...` calls
  - `batch_id` (`UUID NULL FK → voice_survey_batches(id) ON DELETE SET NULL`) — `NULL` for individual calls
  - `employee_user_id` (`UUID NULL FK → users(user_id) ON DELETE SET NULL`) — `NULL` for unmapped external Excel contacts
  - `department_id` (`UUID NULL FK → function(function_id) ON DELETE SET NULL`) — **snapshot** at call initiation
  - `initiated_by_user_id` (`UUID NULL FK → users(user_id) ON DELETE SET NULL`)
  - `recipient_name` (`TEXT NULL`), `recipient_phone` (`TEXT NOT NULL`), `user_identifier` (`TEXT NOT NULL`)
  - `cohort_id` (`TEXT NULL`), `attempt_id` (`TEXT NULL`), `interaction_id` (`TEXT NULL`), `retry_attempt` (`INT NOT NULL DEFAULT 0`)
  - `parent_execution_id` (`UUID NULL FK → voice_call_executions(id) ON DELETE SET NULL`) — links `retry_attempt > 0` rows to the original `retry_attempt = 0` row without a 4th table
  - `is_latest_attempt` (`BOOLEAN NOT NULL DEFAULT true`) — enables fast single-index analytics over the latest outcome per call
  - `call_mode` (`TEXT NOT NULL CHECK (call_mode IN ('campaign_cohort','instant_outbound'))`)
  - `connectivity_status` (`TEXT NULL CHECK (connectivity_status IN ('connected','busy','no_answer','failed'))`)
  - `completion_status` (`TEXT NOT NULL DEFAULT 'queued' CHECK (completion_status IN ('queued','completed','partial','failed'))`)
  - `next_action_status` (`TEXT NULL`), `failure_reason` (`TEXT NULL`)
  - `duration_seconds` (`NUMERIC NULL`), `executed_at` (`TIMESTAMPTZ NULL`), `start_datetime` (`TIMESTAMPTZ NULL`), `end_datetime` (`TIMESTAMPTZ NULL`)
  - `interaction_transcript` (`JSONB NULL`), `initial_agent_variables` (`JSONB NULL`), `final_agent_variables` (`JSONB NULL`), `output_agent_variables` (`JSONB NULL`)
  - `recording_url` (`TEXT NULL`), `recording_storage_path` (`TEXT NULL`)
  - `webhook_event_id` (`UUID NULL FK → voice_webhook_events(id) ON DELETE SET NULL`)
  - `created_at` (`TIMESTAMPTZ NOT NULL DEFAULT now()`), `updated_at` (`TIMESTAMPTZ NOT NULL DEFAULT now()`)
- **Unique & Indexes:**
  - `UNIQUE (user_identifier, retry_attempt)` — supports initial queued row (`retry_attempt = 0`) and separate linked rows for Sarvam retries (`retry_attempt = 1, 2, ...`)
  - `UNIQUE (attempt_id) WHERE attempt_id IS NOT NULL` and `UNIQUE (interaction_id) WHERE interaction_id IS NOT NULL`
  - `(company_id, is_latest_attempt, created_at DESC)`, `(company_id, department_id, is_latest_attempt, created_at DESC)`, `(employee_user_id, created_at DESC)`, `(batch_id) WHERE batch_id IS NOT NULL`, `(parent_execution_id) WHERE parent_execution_id IS NOT NULL`.
- **RLS:** `SELECT` via `is_company_admin(company_id) OR is_super_admin() OR employee_user_id = current_app_user_id() OR (initiated_by_user_id = current_app_user_id())`. *(Restricts health survey data to authorized admins/initiating manager/employee.)*

---

## Section 5 — Table Relationship Diagram (`PROPOSED`)

```mermaid
erDiagram
    companies ||--o{ users : "employs"
    function ||--o{ users : "current dept"
    users ||--o{ users : "manager_id"
    companies ||--o{ voice_agent_access : "assigned"
    outbound_campaigns ||--o{ voice_agent_access : "grants"
    outbound_agents ||--o{ outbound_campaigns : "powers"
    outbound_campaigns ||--o| voice_agent_scenarios : "optional rubric"
    outbound_campaigns ||--o{ voice_agent_sync_logs : "cohort audit"

    companies ||--o{ voice_survey_batches : "NEW owns"
    outbound_campaigns ||--o{ voice_survey_batches : "NEW uses"
    function ||--o{ voice_survey_batches : "NEW default dept"
    users ||--o{ voice_survey_batches : "NEW created_by"

    voice_survey_batches ||--o{ voice_call_executions : "NEW groups"
    companies ||--o{ voice_call_executions : "NEW tenant"
    outbound_campaigns ||--o{ voice_call_executions : "NEW campaign"
    users ||--o{ voice_call_executions : "NEW employee_user_id"
    function ||--o{ voice_call_executions : "NEW dept snapshot"
    voice_webhook_events ||--o| voice_call_executions : "NEW updates"
```

---

## Section 6 — Complete Calling Lifecycle (`VERIFIED` + `PROPOSED`)

1. **Campaign Sync:** `POST /api/voice/sync` (`VoiceService.sync_all`) syncs `outbound_campaigns` and `outbound_agents` from Sarvam.
2. **Manager Selects Department:** Manager queries `users` where `company_id = eff_company_id`, `function_id = selected_dept` (and `manager_id = auth_ctx.user_id` if non-admin manager).
3. **Manager Selects Individual Employee:** Manager searches `users` in authorized scope; calls `POST` execution endpoint (`call_mode='instant_outbound'` via `SarvamService.place_phone_test_call` OR `call_mode='campaign_cohort'` via `cohorts/stream` with 1 user).
4. **Manager Uploads Excel:** Frontend/Backend parses `.xlsx`/`.csv` via `openpyxl`/`pandas`.
5. **Excel Validation & Preview:** Backend validates E.164 phones, deduplicates within file, matches existing `users` by `(company_id, phone/email)` (never creates `users`), returns valid/invalid preview rows without calling Sarvam.
6. **Bulk Call Initiation:** Creates `voice_survey_batches` (persisting `invalid_rows`), inserts `voice_call_executions` (`completion_status='queued'`, `user_identifier=f"lucid-call-{id}"`), chunks valid rows into `<= 1,000` per `SarvamService.stream_cohort_users` call, and logs `cohort_id` in `voice_agent_sync_logs`.
7. **Individual Call Initiation:** Directly inserts `voice_call_executions` (`batch_id=NULL`) and triggers Sarvam (`stream_cohort_users` if campaign-backed, or `place_phone_test_call` if instant outbound).
8. **Sarvam Call Execution:** Sarvam dials according to its campaign schedule, concurrency, and retry policy.
9. **Webhook Reception:** `POST /api/voice/webhooks/sarvam` reads raw bytes, verifies `Sarvam-Signature` + `Sarvam-Timestamp` (`whsec_...`, `<= 300s`), inserts into `voice_webhook_events` (`UNIQUE (provider, idempotency_key)`), enqueues ARQ job, and returns `200 OK`.
10. **Call Result Persistence:** ARQ worker resolves `user_identifier` (or `cohort_id` + phone), upserts `voice_call_executions` (handling `retry_attempt > 0` as a linked attempt row or updating `retry_attempt = 0`), stores `output_agent_variables` + `interaction_transcript`, and downloads recording audio into private `voice-recordings` Storage.
11. **Survey Response Retrieval:** `GET` analytics/results endpoints read `voice_call_executions.output_agent_variables` + `interaction_transcript` with signed recording URLs.
12. **Call Logs & Reporting:** Company-, department-snapshot-, and employee-level aggregations over `voice_call_executions`.

---

## Section 7 — Authorization Matrix

| Role | Company | Department | Employees | Campaigns | Batches | Call Executions & Survey Results |
|---|---|---|---|---|---|---|
| **Super Admin / Developer** | All | All | All | Sync & assign to companies | All (read) | All (with `voice_webhook_events` raw access) |
| **Company Admin** | Own `company_id` | All in own company | All in own company | Assigned via `voice_agent_access` | All in own company | All in own company |
| **Manager** | Own `company_id` | Authorized/own dept | Direct reports (`manager_id = self`) or authorized dept | Assigned to company/user | Own created batches | Only calls initiated by self or for direct reports |
| **Employee** | Own `company_id` | Own `function_id` | Self only | Assigned via `voice_agent_access` | None | Own `employee_user_id = self` only |

---

## Section 8 — Redundancy Analysis

- **Tables NOT to create:** `voice_survey_campaigns` (reuse `outbound_campaigns` + `voice_agent_access`), `voice_survey_cohorts` (reuse `voice_agent_sync_logs`), `voice_survey_responses` (fold `output_agent_variables JSONB` into `voice_call_executions`), `departments` / `employees` / `managers` (reuse `function`, `users`, `users.manager_id`).
- **Existing tables reused:** `companies`, `function`, `users`, `roles`, `user_role_assignments`, `outbound_campaigns`, `outbound_agents`, `voice_agent_access`, `voice_agent_sync_logs`, `voice_agent_scenarios`.
- **Data kept exclusively in Sarvam:** Agent prompts/voices, dialling windows, concurrency/dial-rate settings, retry intervals/policies.

---

## Section 9 — Migration Plan (Ordered, Not Executed)

1. **Migration 1 (`voice_survey_batches`):** Create `public.voice_survey_batches` with FKs to `companies`, `outbound_campaigns`, `function`, `users`, plus RLS.
2. **Migration 2 (`voice_webhook_events`):** Create `public.voice_webhook_events` with `UNIQUE (provider, idempotency_key)` and `is_super_admin()`-only RLS.
3. **Migration 3 (`voice_call_executions`):** Create `public.voice_call_executions` with FKs to `companies`, `outbound_campaigns`, `voice_survey_batches`, `users`, `function`, `voice_webhook_events`, unique indexes on `attempt_id` & `interaction_id`, and scoped RLS.
4. **Migration 4 (Storage):** Create private `voice-recordings` bucket (`public = false`) with company-scoped policies.
*(Rollback: drop tables/bucket in reverse order; zero impact on existing `outbound_campaigns`, `voice_agent_access`, or `roleplay_*` tables.)*

---

## Section 10 — Final Recommendation

- **Mandatory (Minimum Viable Schema):** `voice_survey_batches`, `voice_webhook_events`, `voice_call_executions`, and private `voice-recordings` Storage bucket.
- **Optional:** `voice_agent_scenarios` rubric fallback if any Sarvam agent does not return a score in `output_agent_variables`.
- **Not Required:** Separate cohort, cycle, survey-response, or department-access tables.

---

## Answers to the 15 Technical Questions (`VERIFIED` / `PROPOSED`)

1. **Own DB record per call execution?** Yes (`voice_call_executions`)—`voice_agent_sync_logs` is an audit log that masks phone numbers (`sanitizer.py:94`) and lacks attempt/variable columns.
2. **Dept-wise & Excel use same batch architecture?** Yes (`voice_survey_batches` with `source_type` `'department' | 'excel_upload'`).
3. **Individual call: batch record or direct execution?** Direct `voice_call_executions` with `batch_id = NULL` (`PROPOSED`).
4. **Sarvam campaign IDs → Lucid companies?** Already solved by `outbound_campaigns` + `voice_agent_access (access_type='company')` (`VERIFIED`).
5. **Sync without storing full configs?** Yes; `outbound_campaigns` only needs `id`, `sarvam_campaign_id`, `campaign_name`, `campaign_status`, `outbound_agent_id` (`VERIFIED`).
6. **Employee IDs → Sarvam `user_identifier`?** Generate `lucid-call-{execution_uuid}` on `voice_call_executions` and pass as `user_identifier` in `cohorts/stream`; never pass raw `users.user_id` as an untrusted external lookup without verifying `company_id` (`PROPOSED`).
7. **Multiple attempts for same employee?** Separate `voice_call_executions` rows per `attempt_id` (`retry_attempt` `0, 1, 2…`) linked to the same `employee_user_id` / `batch_id` (`PROPOSED`).
8. **Track retries without duplicating original call?** Key each attempt by `UNIQUE (attempt_id)` (`sarvam://schemas/webhook-payload` guarantees `attempt_id` is unique per attempt) (`VERIFIED`).
9. **Webhook events separate from final call records?** Yes (`voice_webhook_events`) because `voice_webhook_events` must accept unmatched/invalid-signature payloads before `company_id` is known (`PROPOSED`).
10. **Store health survey `output_agent_variables` in JSONB?** Yes—`voice_call_executions.output_agent_variables JSONB` preserves arbitrary per-agent survey schemas without migrations (`PROPOSED`).
11. **Transcripts & recordings?** Store `interaction_transcript JSONB` on `voice_call_executions`; download recording bytes in ARQ worker via `SarvamService.get_interaction_recording` into private `voice-recordings` Storage (`PROPOSED`).
12. **Excel upload history & invalid records?** Retain `original_filename`, counts, and `invalid_rows JSONB` on `voice_survey_batches` (`PROPOSED`).
13. **Managers access only authorized employee results?** Enforce `company_id` + `manager_id = current_app_user_id()` (or `is_company_admin(company_id)`) in backend queries and RLS (`PROPOSED`).
14. **Webhook failure recovery?** `voice_webhook_events.processing_status` (`pending | unmatched | failed | processed`) + `retry_count` + ARQ retries + periodic `SarvamService.list_attempts` reconciliation (`PROPOSED`).
15. **Unmapped user in webhook?** Store in `voice_webhook_events` with `processing_status = 'unmatched'` (quarantined to `is_super_admin()`/`service_role`) and retry via deferred ARQ job (`PROPOSED`).

---

## Section 11 — Second-Pass Architecture Validation (`VERIFIED` / `PROPOSED` / `REJECTED` / `UNVERIFIED`)

- **`check_user_permission()` Scope Finding (`VERIFIED`):** `Backend/utils/db/permissions.py:101-140` queries `user_role_assignments` for `is_active` and `roles(level, name)` **without** checking `scope_type`, `scope_id`, `expires_at`, `company_id`, `manager_id`, or `function_id`, and caches `user_max_role_level:{user_id}` globally for 60s. Before enabling department-scoped managers, add a scope-aware helper (using `user_role_assignments.scope_type`/`scope_id`/`expires_at` + `users.manager_id`) without creating a new RBAC system.
- **Sarvam Excel Dispatch Decision (`VERIFIED` + `PROPOSED`):** `SarvamService` (`Backend/services/voice/sarvam_service.py`) implements `stream_cohort_users` and `place_phone_test_call` (not `cohorts/upload`). Lucid should parse/validate Excel in its own backend (`openpyxl`/`pandas`), preview valid/invalid rows, map to `users.user_id`, and dispatch valid rows via `stream_cohort_users` (`<= 1,000`/batch) rather than delegating raw CSV parsing to Sarvam.
- **Rejected Redundant Tables (`REJECTED`):** `voice_survey_campaigns`, `voice_survey_cohorts`, `voice_survey_responses`, `voice_call_attempts` (handled by `voice_call_executions` with `parent_execution_id`, `is_latest_attempt`, and `UNIQUE (user_identifier, retry_attempt)`), and duplicate `departments`/`employees`/`managers` tables.
- **Unresolved Before Migration (`UNVERIFIED`):** Production (`fmkikkebrxyzjsffqgex`) schema parity (MCP access denied during audit) and empty `Backend/migrations/20261209_voice_global_catalog_and_access.sql` in repo; exact `output_agent_variables` keys per Sarvam survey agent.
