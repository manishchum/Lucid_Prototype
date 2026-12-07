import manifest from "./avatar-manifest.json";

/**
 * Preset profile avatars: Frontend/public/avatars/mc-<n>.svg.
 * The list comes from avatar-manifest.json, which `npm run avatars:build` generates from the
 * files in that folder. The backend only accepts these paths for users.avatar_url.
 */
const COLORS = ((manifest as { colors?: Record<string, string> }).colors ?? {}) as Record<string, string>;

export const PRESET_AVATARS = (manifest.avatars as string[]).map((id, i) => ({
  id,
  src: `/avatars/${id}.svg`,
  label: `Avatar ${i + 1}`,
  color: COLORS[id] ?? null, // the avatar's background colour
}));

export const isPresetAvatar = (src?: string | null): src is string =>
  !!src && PRESET_AVATARS.some((a) => a.src === src);

/** Stable pick for a user who has no avatar saved yet (same id always gives the same avatar). */
export function defaultAvatarFor(userId?: string | null): string | null {
  if (!PRESET_AVATARS.length) return null;
  let hash = 0;
  for (const ch of String(userId ?? "")) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return PRESET_AVATARS[hash % PRESET_AVATARS.length].src;
}

/** What to draw for a user: their saved avatar, else their stable default (null if no avatars exist yet). */
export const resolveAvatar = (src?: string | null, userId?: string | null): string | null =>
  isPresetAvatar(src) ? src : defaultAvatarFor(userId);

/** Background colour of the avatar a user ends up with (null if unknown). The profile cover is tinted with it. */
export const resolveAvatarColor = (src?: string | null, userId?: string | null): string | null => {
  const resolved = resolveAvatar(src, userId);
  return PRESET_AVATARS.find((a) => a.src === resolved)?.color ?? null;
};
