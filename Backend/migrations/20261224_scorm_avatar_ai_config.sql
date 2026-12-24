-- SCORM avatar provider/model configuration and usage accounting.
-- Provider secrets remain in the server environment; provider/model/face and
-- pricing are database configuration.

ALTER TABLE public.ai_model_configs
    ADD COLUMN IF NOT EXISTS unit_cost_usd NUMERIC(12,8) NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS usage_unit TEXT;

ALTER TABLE public.ai_provider_config
    ADD COLUMN IF NOT EXISTS settings JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE public.ai_usage_logs
    ADD COLUMN IF NOT EXISTS usage_quantity NUMERIC,
    ADD COLUMN IF NOT EXISTS usage_unit TEXT,
    ADD COLUMN IF NOT EXISTS duration_seconds NUMERIC;

DO $$
DECLARE
    v_feature_id UUID;
BEGIN
    INSERT INTO public.ai_features (feature_key, feature_name, description, is_active)
    VALUES (
        'scorm_avatar_generation',
        'SCORM Avatar Generation',
        'Provider/model and per-unit pricing for SCORM avatar rendering.',
        TRUE
    )
    ON CONFLICT (feature_key) DO UPDATE
    SET is_active = TRUE, updated_at = NOW()
    RETURNING feature_id INTO v_feature_id;

    INSERT INTO public.ai_model_configs (
        feature_id, provider, model_name, enabled, priority,
        unit_cost_usd, usage_unit
    )
    -- Default public Simli rate; update this DB value for the account's plan.
    SELECT v_feature_id, 'simli', 'fasttalk', TRUE, 1, 0.009, 'minutes'
    WHERE NOT EXISTS (
        SELECT 1 FROM public.ai_model_configs
        WHERE feature_id = v_feature_id AND provider = 'simli'
    );

    INSERT INTO public.ai_provider_config (provider_name, enabled, priority, api_env_name, settings)
    VALUES (
        'simli', FALSE, 100, 'SIMLI_API_KEY',
        jsonb_build_object('face_id', '14c60d62-6ebf-424d-b626-1f4f91c33b04')
    )
    ON CONFLICT (provider_name) DO UPDATE
    SET enabled = FALSE,
        api_env_name = COALESCE(ai_provider_config.api_env_name, EXCLUDED.api_env_name),
        settings = CASE
            WHEN COALESCE(ai_provider_config.settings, '{}'::jsonb) ? 'face_id'
                THEN ai_provider_config.settings
            ELSE EXCLUDED.settings
        END;
END $$;

-- Translation is already used by the non-SCORM video path. Ensure the same
-- DB-configured gateway feature exists for selected SCORM languages.
DO $$
DECLARE
    v_feature_id UUID;
BEGIN
    INSERT INTO public.ai_features (feature_key, feature_name, description, is_active)
    VALUES ('video_script_translation', 'Video Script Translation', 'Translate narration scripts for enabled company languages.', TRUE)
    ON CONFLICT (feature_key) DO UPDATE SET is_active = TRUE, updated_at = NOW()
    RETURNING feature_id INTO v_feature_id;

    INSERT INTO public.ai_model_configs (feature_id, provider, model_name, temperature, top_p, max_tokens, enabled, priority)
    SELECT v_feature_id, 'gemini', 'gemini-2.5-flash', 0.2, 0.95, 2048, TRUE, 1
    WHERE NOT EXISTS (
        SELECT 1 FROM public.ai_model_configs WHERE feature_id = v_feature_id AND enabled = TRUE
    );

    INSERT INTO public.ai_prompts (feature_id, prompt_type, prompt, version, enabled)
    SELECT v_feature_id, 'default',
        'Translate the following enterprise training narration into {{languageName}}. Preserve technical terms, numbers, meaning, and professional tone. Return only the translated narration.\n\n{{script}}',
        1, TRUE
    WHERE NOT EXISTS (
        SELECT 1 FROM public.ai_prompts WHERE feature_id = v_feature_id AND prompt_type = 'default' AND enabled = TRUE
    );
END $$;
