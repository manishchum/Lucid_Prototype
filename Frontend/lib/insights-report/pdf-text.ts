/**
 * Text that the built-in PDF fonts can draw. jsPDF's standard fonts cover Latin text (Windows-1252):
 * anything else (Hindi, Bengali, emoji ...) would come out as garbage, so it becomes "?" instead.
 */
const ALLOWED_EXTRA = new Set([
  0x2013, 0x2014, 0x2018, 0x2019, 0x201c, 0x201d, 0x2022, 0x2026, 0x20ac, 0x2122,
])

const supported = (c: number) => (c >= 0x20 && c <= 0x7e) || (c >= 0xa0 && c <= 0xff) || ALLOWED_EXTRA.has(c)

export function pdfSafe(input: unknown): string {
  const s = String(input ?? "").replace(/[\u0000-\u001f\u007f]+/g, " ").replace(/\s+/g, " ").trim()
  let out = ""
  for (const ch of s) {
    const c = ch.codePointAt(0) ?? 0
    out += supported(c) ? ch : "?"
  }
  return out.replace(/\?{2,}/g, "?")
}

/** True when most of the visible characters cannot be drawn (so a fallback label reads better than "?"). */
export function mostlyUnreadable(original: string, _safe?: string): boolean {
  const visible = [...original].filter((ch) => /\S/.test(ch))
  if (visible.length === 0) return false
  const lost = visible.filter((ch) => !supported(ch.codePointAt(0) ?? 0)).length
  return lost > 0 && lost >= visible.length / 2
}

/** A safe, short file-name fragment. */
export function slug(input: string, max = 40): string {
  return pdfSafe(input).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, max) || "report"
}
