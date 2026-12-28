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

export function formatDateRange(fromIso: string, toIso: string): string {
  const fmt = (iso: string) =>
    new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" })
  return `${fmt(fromIso)} – ${fmt(toIso)}`
}
