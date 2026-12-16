export type DemoRoleMode = "user" | "admin"

const STORAGE_KEY_PREFIX = "lucid:demo-role-override"

/**
 * Parses comma-separated user IDs or emails from NEXT_PUBLIC_DEMO_ROLE_SWITCH_IDS.
 */
export function getDemoRoleSwitchAllowlist(): Set<string> {
  const raw = process.env.NEXT_PUBLIC_DEMO_ROLE_SWITCH_IDS || ""
  return new Set(
    raw
      .split(",")
      .map((entry) => entry.trim().toLowerCase())
      .filter(Boolean)
  )
}

/**
 * Checks whether the current user (by email or user_id) is allowed to switch demo roles.
 */
export function isDemoRoleSwitchEligible(
  email?: string | null,
  userId?: string | null
): boolean {
  const allowlist = getDemoRoleSwitchAllowlist()
  if (allowlist.size === 0) return false

  const normalizedEmail = (email || "").trim().toLowerCase()
  const normalizedUserId = (userId || "").trim().toLowerCase()

  return (
    (Boolean(normalizedEmail) && allowlist.has(normalizedEmail)) ||
    (Boolean(normalizedUserId) && allowlist.has(normalizedUserId))
  )
}

function getStorageKey(userId: string): string {
  return `${STORAGE_KEY_PREFIX}:${userId.trim().toLowerCase()}`
}

/**
 * Reads the persisted demo role mode for the given user ID/email, defaulting to "user" (Option A).
 */
export function getSavedDemoRole(userKey?: string | null): DemoRoleMode {
  if (typeof window === "undefined" || !userKey) return "user"
  try {
    const val = window.localStorage.getItem(getStorageKey(userKey))
    if (val === "admin" || val === "user") return val
  } catch {
    // ignore storage errors
  }
  return "user"
}

/**
 * Persists the selected demo role mode for the given user ID/email.
 */
export function setSavedDemoRole(userKey: string, role: DemoRoleMode): void {
  if (typeof window === "undefined" || !userKey) return
  try {
    window.localStorage.setItem(getStorageKey(userKey), role)
  } catch {
    // ignore storage errors
  }
}

/**
 * Clears the persisted demo role override for the given user ID/email.
 */
export function clearSavedDemoRole(userKey?: string | null): void {
  if (typeof window === "undefined" || !userKey) return
  try {
    window.localStorage.removeItem(getStorageKey(userKey))
  } catch {
    // ignore storage errors
  }
}
