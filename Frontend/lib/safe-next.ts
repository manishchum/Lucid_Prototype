/**
 * Post-login redirect target taken from the `?next=` query parameter.
 * Only same-origin, absolute-path targets are accepted (open-redirect safe):
 * must start with a single "/", and contain no backslash, scheme, or control characters.
 */
export const DEFAULT_POST_LOGIN_PATH = "/employee/welcome"

export function safeNextPath(raw: string | null | undefined): string | null {
  if (!raw) return null
  let value = raw.trim()
  try {
    value = decodeURIComponent(value)
  } catch {
    return null
  }
  if (!value.startsWith("/") || value.startsWith("//")) return null
  if (value.includes("\\") || /[\u0000-\u001f\u007f]/.test(value)) return null
  if (/^\/+[a-z][a-z0-9+.-]*:/i.test(value)) return null
  return value
}

export function postLoginPath(searchParams: { get(name: string): string | null } | null | undefined): string {
  return safeNextPath(searchParams?.get("next")) ?? DEFAULT_POST_LOGIN_PATH
}
