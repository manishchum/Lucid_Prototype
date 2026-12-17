-- ============================================================================
-- Migration: 20261214_04_voice_recordings_storage_policies.sql
-- Description: Registers the private 'voice-recordings' Supabase Storage bucket
--              and restrictive company/admin-scoped storage.objects policies.
--              Authorized managers/employees receive short-lived signed URLs
--              from the backend (service_role) after execution-level auth checks.
-- Target Env:  Development (tdfbbeeviegrzapznyfr) ONLY.
-- Execution:   DO NOT auto-execute. Review and run manually in DEV Supabase.
-- ============================================================================

BEGIN;

-- Do not overwrite existing bucket configuration if already present
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES (
    'voice-recordings',
    'voice-recordings',
    false,
    52428800,
    ARRAY['audio/mpeg', 'audio/wav', 'audio/x-wav', 'audio/ogg', 'audio/webm', 'audio/mp4']
)
ON CONFLICT (id) DO NOTHING;

-- Storage path convention: {company_id}/{execution_id}/{interaction_id}.wav
-- Direct authenticated reads are restricted to super admins and company admins
-- for their own company folder. Managers/employees receive short-lived signed URLs
-- from the backend only after verifying access to the corresponding execution row.
DROP POLICY IF EXISTS "Voice Recordings Admin Read Policy" ON storage.objects;
CREATE POLICY "Voice Recordings Admin Read Policy"
    ON storage.objects
    FOR SELECT
    TO authenticated
    USING (
        bucket_id = 'voice-recordings'
        AND (
            public.is_super_admin()
            OR (
                (storage.foldername(name))[1] ~* '^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$'
                AND public.is_company_admin(((storage.foldername(name))[1])::uuid)
            )
        )
    );

-- Uploads are performed by backend ARQ workers (service_role) or super admins
DROP POLICY IF EXISTS "Voice Recordings Admin Write Policy" ON storage.objects;
CREATE POLICY "Voice Recordings Admin Write Policy"
    ON storage.objects
    FOR INSERT
    TO authenticated
    WITH CHECK (
        bucket_id = 'voice-recordings'
        AND public.is_super_admin()
    );

-- Restrict direct authenticated deletions to super admins only to protect health audit records
DROP POLICY IF EXISTS "Voice Recordings Admin Delete Policy" ON storage.objects;
CREATE POLICY "Voice Recordings Admin Delete Policy"
    ON storage.objects
    FOR DELETE
    TO authenticated
    USING (
        bucket_id = 'voice-recordings'
        AND public.is_super_admin()
    );

COMMIT;
