-- completed_at must be NULL until a call is actually finished. A legacy DEFAULT now() stamped every
-- new session as completed at creation, so the realtime endpoint rejected it ("already completed").
ALTER TABLE public.roleplay_sessions ALTER COLUMN completed_at DROP DEFAULT;
