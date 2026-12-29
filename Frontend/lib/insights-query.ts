/** Pure helpers: URL query string <-> insights filters <-> backend API params. No DOM access. */
import type { InsightsQuery } from "@/components/developer-insights/types"

export const DEFAULT_TZ = "Asia/Kolkata"
export const DEFAULT_MAX_RANGE_DAYS = 365
export const DAY_PRESETS = [7, 30, 90]

export const DEFAULT_QUERY: InsightsQuery = {
  companyId: "all",
  days: 30,
  dateFrom: null,
  dateTo: null,
  surface: "all",
  language: "all",
  excludeInternal: true,
  tz: DEFAULT_TZ,
}

type ParamReader = { get(name: string): string | null }

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i
const DATE_RE = /^\d{4}-\d{2}-\d{2}$/
const TZ_RE = /^[A-Za-z_]+(?:[\/+-][A-Za-z0-9_+-]+){0,2}$/

/** Parse YYYY-MM-DD into a UTC day number (ms), or null when not a real calendar date. */
export function parseIsoDate(s: string | null | undefined): number | null {
  if (!s || !DATE_RE.test(s)) return null
  const [y, m, d] = s.split("-").map(Number)
  const t = Date.UTC(y, m - 1, d)
  const back = new Date(t)
  if (back.getUTCFullYear() !== y || back.getUTCMonth() !== m - 1 || back.getUTCDate() !== d) return null
  return t
}

/** Inclusive number of days between two ISO dates, or null when either is invalid. */
export function rangeLengthDays(from: string, to: string): number | null {
  const a = parseIsoDate(from)
  const b = parseIsoDate(to)
  if (a === null || b === null) return null
  return Math.round((b - a) / 86400000) + 1
}

/** Returns an error message for an invalid custom range, or null when valid. */
export function validateRange(from: string | null, to: string | null, maxDays = DEFAULT_MAX_RANGE_DAYS): string | null {
  if (!from || !to) return "Choose both a start and an end date."
  const n = rangeLengthDays(from, to)
  if (n === null) return "Enter valid dates."
  if (n < 1) return "The start date must be on or before the end date."
  if (n > maxDays) return `The range can be at most ${maxDays} days.`
  return null
}

export function isValidTimezone(tz: string): boolean {
  if (!TZ_RE.test(tz)) return false
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz })
    return true
  } catch {
    return false
  }
}

/** Lenient parse: unknown or invalid values fall back to the defaults. */
export function parseQuery(
  params: ParamReader,
  opts: { maxRangeDays?: number; presets?: number[] } = {},
): InsightsQuery {
  const maxRange = opts.maxRangeDays ?? DEFAULT_MAX_RANGE_DAYS
  const presets = opts.presets?.length ? opts.presets : DAY_PRESETS
  const q: InsightsQuery = { ...DEFAULT_QUERY }

  const company = params.get("company")
  if (company && UUID_RE.test(company)) q.companyId = company

  const days = Number(params.get("days"))
  if (Number.isInteger(days) && presets.includes(days)) q.days = days

  const from = params.get("from")
  const to = params.get("to")
  if (from && to && validateRange(from, to, maxRange) === null) {
    q.dateFrom = from
    q.dateTo = to
  }

  const platform = params.get("platform")
  if (platform === "web" || platform === "mobile") q.surface = platform

  const language = params.get("language")
  if (language && language.length <= 64 && language !== "all") q.language = language

  if (params.get("internal") === "1") q.excludeInternal = false

  const tz = params.get("tz")
  if (tz && isValidTimezone(tz)) q.tz = tz
  return q
}

/** Only non-default values are written, so the default view has a clean URL. */
export function serializeQuery(q: InsightsQuery): URLSearchParams {
  const p = new URLSearchParams()
  if (q.companyId !== "all") p.set("company", q.companyId)
  if (q.dateFrom && q.dateTo) {
    p.set("from", q.dateFrom)
    p.set("to", q.dateTo)
  } else if (q.days !== DEFAULT_QUERY.days) {
    p.set("days", String(q.days))
  }
  if (q.surface !== "all") p.set("platform", q.surface)
  if (q.language !== "all") p.set("language", q.language)
  if (!q.excludeInternal) p.set("internal", "1")
  if (q.tz !== DEFAULT_TZ) p.set("tz", q.tz)
  return p
}

/** Backend params, as in the v2 contract. */
export function toApiParams(q: InsightsQuery): URLSearchParams {
  const p = new URLSearchParams()
  if (q.companyId !== "all") p.set("company_id", q.companyId)
  if (q.dateFrom && q.dateTo) {
    p.set("date_from", q.dateFrom)
    p.set("date_to", q.dateTo)
  } else {
    p.set("days", String(q.days))
  }
  if (q.surface !== "all") p.set("surface", q.surface)
  if (q.language !== "all") p.set("language", q.language)
  p.set("exclude_internal", q.excludeInternal ? "true" : "false")
  p.set("tz", q.tz)
  return p
}
