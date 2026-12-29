/** Small display helpers for the developer content insights page. Pure functions. */

export const DAY_LABELS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"] as const

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "–"
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`
  const h = Math.floor(m / 60)
  return `${h}h ${String(m % 60).padStart(2, "0")}m`
}

export function formatPct(value: number | null | undefined, digits = 0): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–"
  return `${value.toFixed(digits)}%`
}

export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–"
  return value.toLocaleString("en-IN")
}

export function hourLabel(hour: number): string {
  return `${String(hour).padStart(2, "0")}:00`
}

/** 0..1 intensity of a heatmap cell relative to the busiest cell (0 when there is no data). */
export function heatIntensity(value: number, max: number): number {
  if (!max || max <= 0 || value <= 0) return 0
  return Math.min(1, value / max)
}

export function formatDateRange(fromIso: string, toIso: string, tz = "Asia/Kolkata"): string {
  const fmt = (d: Date) =>
    d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: safeTz(tz) })
  // The end of a range is exclusive (a custom range ends at midnight, the start of the next day), so the
  // last day shown is the one containing the instant just before it.
  const end = new Date(new Date(toIso).getTime() - 1)
  return `${fmt(new Date(fromIso))} – ${fmt(Number.isNaN(end.getTime()) ? new Date(toIso) : end)}`
}

/** "12 min" style minutes from seconds (for the peak-times minutes metric). */
export function formatMinutes(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "–"
  const m = Math.max(0, seconds) / 60
  return m >= 10 ? `${Math.round(m).toLocaleString("en-IN")} min` : `${m.toFixed(1)} min`
}

/** Divide a weekday total by how many of that weekday are in the range. Guards zero/missing counts. */
export function perDayAvg(total: number, dow: number, weekdayCounts: Record<string, number> | null | undefined): number {
  const n = weekdayCounts?.[String(dow)]
  if (!n || n <= 0 || !Number.isFinite(n)) return 0
  return total / n
}

function safeTz(tz: string | undefined): string | undefined {
  if (!tz) return undefined
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz })
    return tz
  } catch {
    return undefined
  }
}

/** Absolute date and time in the given IANA timezone, e.g. "29 Dec 2026, 10:40 am". */
export function formatDateTimeTz(iso: string | null | undefined, tz?: string): string {
  if (!iso) return "–"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return "–"
  return d.toLocaleString("en-IN", {
    day: "numeric", month: "short", year: "numeric", hour: "numeric", minute: "2-digit", timeZone: safeTz(tz),
  })
}

export function formatDateTz(iso: string | null | undefined, tz?: string): string {
  if (!iso) return "–"
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return "–"
  return d.toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: safeTz(tz) })
}

/** Short x-axis label for a YYYY-MM-DD day, e.g. "29 Dec". Rendered in UTC so the day never shifts. */
export function shortDay(day: string): string {
  const d = new Date(`${day}T00:00:00Z`)
  if (Number.isNaN(d.getTime())) return day
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })
}

/** Hours elapsed between an ISO time and now (null when invalid). */
export function hoursSince(iso: string | null | undefined, now: Date = new Date()): number | null {
  if (!iso) return null
  const t = new Date(iso).getTime()
  if (Number.isNaN(t)) return null
  return Math.max(0, (now.getTime() - t) / 3600000)
}

/** "just now", "5 minutes ago", "3 hours ago", "2 days ago". */
export function relativeTime(iso: string | null | undefined, now: Date = new Date()): string {
  const h = hoursSince(iso, now)
  if (h === null) return "never"
  const mins = Math.floor(h * 60)
  if (mins < 1) return "just now"
  if (mins < 60) return `${mins} minute${mins === 1 ? "" : "s"} ago`
  const hrs = Math.floor(h)
  if (hrs < 48) return `${hrs} hour${hrs === 1 ? "" : "s"} ago`
  const days = Math.floor(h / 24)
  return `${days} day${days === 1 ? "" : "s"} ago`
}

/** "N hours" / "N days" label for the stale-data hint. */
export function staleLabel(hours: number): string {
  if (hours < 48) return `${Math.floor(hours)} hours`
  return `${Math.floor(hours / 24)} days`
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-IN")} ${n === 1 ? one : many}`
}


const LANGUAGE_LABELS: Record<string, string> = {
  en: "English",
  hinglish: "Hindi (Hinglish)",
  hindi: "Hindi",
  bengali: "Bengali",
  tamil: "Tamil",
  telugu: "Telugu",
  marathi: "Marathi",
  kannada: "Kannada",
  german: "German",
  spanish: "Spanish",
  french: "French",
  italian: "Italian",
  russian: "Russian",
  polish: "Polish",
  ukrainian: "Ukrainian",
  romanian: "Romanian",
  dutch: "Dutch",
  punjabi: "Punjabi",
  gujarati: "Gujarati",
  urdu: "Urdu",
  odia: "Odia",
  other: "Other",
}

/** A language code as a person would say it ("hinglish" -> "Hindi (Hinglish)"). Unknown codes are capitalised. */
export function languageLabel(code: string | null | undefined): string {
  const c = (code ?? "").trim().toLowerCase()
  if (!c) return "Unknown"
  return LANGUAGE_LABELS[c] ?? c.charAt(0).toUpperCase() + c.slice(1)
}
