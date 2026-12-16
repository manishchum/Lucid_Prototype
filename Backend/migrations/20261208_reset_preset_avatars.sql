-- Preset pixel-art avatars were removed; users now upload their own photo.
-- Users without a photo show a default silhouette, so clear the old preset paths.
UPDATE public.users
SET avatar_url = NULL
WHERE avatar_url LIKE '/avatars/mc-%';
