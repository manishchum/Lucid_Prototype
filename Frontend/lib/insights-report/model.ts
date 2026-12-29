/**
 * Content insights report: everything the PDF says, as final text and numbers.
 * Pure (no drawing, no browser APIs) so it can be tested on its own.
 */
import { compareRows } from "@/components/developer-insights/CompareTable"
import { groupLanguages } from "@/components/developer-insights/LanguageSection"
import { buildLines, sortLines } from "@/components/developer-insights/ModulesSection"
import { LOW_SAMPLE } from "@/components/developer-insights/OutcomesSection"
import type { ContentInsights, InsightsFilters, InsightsQuery } from "@/components/developer-insights/types"
import {
  DAY_LABELS, formatCount, formatDateRange, formatDateTimeTz, formatDateTz, formatDuration, formatPct,
  hoursSince, hourLabel, languageLabel, relativeTime,
} from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL, platformLabel, typeLabel } from "@/lib/insights-terms"
import { mostlyUnreadable, pdfSafe } from "./pdf-text"

export interface ReportOptions {
  /** Shown on the cover ("Prepared for ..."). Optional. */
  preparedFor?: string
  /** False replaces module names with "Module 1, 2 ..." (for a report that may leave the company). */
  showModuleNames: boolean
  /** True lists every module line; false lists the busiest ones. */
  includeAllModules: boolean
  now?: Date
}

export const LIMITS = { modules: 24, modulesAll: 400, quiz: 10, quizAll: 40, unplayed: 8, unplayedAll: 40, languages: 6 }
const DAYS_BEFORE_WEEKLY_BARS = 62

export interface ReportModel {
  title: string
  subtitle: string
  period: string
  generatedAt: string
  scope: { label: string; value: string }[]
  kpis: { label: string; value: string }[]
  highlights: string[]
  compare: { label: string; podcast: string; video: string; both: string; strong: boolean }[]
  groups: { label: string; podcast: number | null; video: number | null }[]
  trend: { points: { label: string; podcast: number; video: number }[]; weekly: boolean }
  heat: { values: number[][]; max: number; total: number; busiest: string | null; zoneLabel: string }
  languages: { rows: { label: string; plays: number; share: number; podcast: string; video: string }[]; hidden: number }
  modules: {
    rows: { name: string; type: "podcast" | "video"; plays: number; learners: number; finished: string; played: number | null; reached: number | null; tried: string }[]
    total: number
    note: string | null
  }
  quiz: { rows: { module: string; cells: string[] }[]; total: number; note: string | null }
  unplayed: { rows: { module: string; availableAs: string; openers: string }[]; total: number; note: string | null }
  dataNotes: { lastPlay: string; recordingStarted: string; platforms: { label: string; plays: number; share: number }[]; stale: string | null }
  glossary: { term: string; text: string }[]
  /** Reminders shown before download (not printed). */
  warnings: string[]
}

// ---------------- helpers ----------------

function addDays(day: string, n: number): string {
  const d = new Date(`${day}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + n)
  return d.toISOString().slice(0, 10)
}

function localDay(iso: string, tz: string): string {
  try {
    return new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(iso))
  } catch {
    return iso.slice(0, 10)
  }
}

function shortDay(day: string): string {
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })
}

/** Every calendar day in the period (days with no plays are drawn as empty bars). Exported for tests. */
export function periodDays(fromIso: string, toIso: string, tz: string): string[] {
  const start = localDay(fromIso, tz)
  const end = localDay(new Date(new Date(toIso).getTime() - 1).toISOString(), tz)
  if (end < start) return [start]
  const out: string[] = []
  for (let d = start; d <= end && out.length < 400; d = addDays(d, 1)) out.push(d)
  return out
}

/** Plays per day for both types, weekly when the period is long. Exported for tests. */
export function buildTrend(data: ContentInsights): ReportModel["trend"] {
  const days = periodDays(data.meta.from, data.meta.to, data.meta.timezone)
  const byDay = new Map<string, { podcast: number; video: number }>()
  for (const r of data.daily) {
    const e = byDay.get(r.day) ?? { podcast: 0, video: 0 }
    e[r.content_type] += r.sessions
    byDay.set(r.day, e)
  }
  const daily = days.map((d) => ({ day: d, ...(byDay.get(d) ?? { podcast: 0, video: 0 }) }))
  if (daily.length <= DAYS_BEFORE_WEEKLY_BARS) {
    return { weekly: false, points: daily.map((d) => ({ label: shortDay(d.day), podcast: d.podcast, video: d.video })) }
  }
  const points: ReportModel["trend"]["points"] = []
  for (let i = 0; i < daily.length; i += 7) {
    const chunk = daily.slice(i, i + 7)
    points.push({
      label: shortDay(chunk[0].day),
      podcast: chunk.reduce((n, d) => n + d.podcast, 0),
      video: chunk.reduce((n, d) => n + d.video, 0),
    })
  }
  return { weekly: true, points }
}

function scopeSurface(s: "all" | "web" | "mobile"): string {
  return s === "all" ? "Mobile app and website" : s === "mobile" ? "Mobile app only" : "Website only"
}

function plural(n: number, one: string, many = `${one}s`): string {
  return `${formatCount(n)} ${n === 1 ? one : many}`
}

// ---------------- the model ----------------

export function buildReportModel(
  data: ContentInsights,
  _query: InsightsQuery,
  filters: InsightsFilters | null,
  options: ReportOptions,
): ReportModel {
  // Describe the data that is actually here: the server echoes the filters it applied in `meta`.
  const companyId = data.meta.company_id ?? "all"
  const surface = data.meta.surface ?? "all"
  const language = data.meta.language ?? "all"
  const now = options.now ?? new Date()
  const tz = data.meta.timezone
  const tzLabel = filters?.timezones?.find((t) => t.id === tz)?.label ?? tz
  const names = options.showModuleNames

  // Names: a stable "Module n" label (by how much each module was played) when names are hidden.
  const order = [...data.modules].sort((a, b) => b.total_sessions - a.total_sessions || (a.module_title ?? "").localeCompare(b.module_title ?? ""))
  const anon = new Map(order.map((m, i) => [m.processed_module_id, `Module ${i + 1}`]))
  let unplayedCounter = 0
  const nameOf = (id: string, title: string | null, unplayed = false): string => {
    if (!names) return unplayed ? `Not played: module ${++unplayedCounter}` : anon.get(id) ?? "Module"
    const safe = pdfSafe(title)
    if (!safe || mostlyUnreadable(title ?? "", safe)) return anon.get(id) ?? "Untitled module"
    return safe
  }

  const company = companyId === "all"
    ? "All companies"
    : pdfSafe(filters?.companies.find((c) => c.company_id === companyId)?.name) || "Selected company"
  const period = formatDateRange(data.meta.from, data.meta.to, tz)
  const scope = [
    { label: "Time period", value: `${period} (${data.meta.days} ${data.meta.days === 1 ? "day" : "days"})` },
    { label: "Company", value: company },
    { label: "Where it was played", value: scopeSurface(surface) },
    { label: "Language", value: language === "all" ? "All languages" : languageLabel(language) },
    { label: "Time zone", value: tzLabel },
    { label: "Our own team's accounts", value: data.meta.exclude_internal ? "Left out" : "Included" },
  ]
  const prepared = pdfSafe(options.preparedFor).slice(0, 80)
  if (prepared) scope.push({ label: "Prepared for", value: prepared })

  const { podcast, video, all } = data.summary
  const kpis = [
    { label: "Learners who played", value: formatCount(all.learners) },
    { label: "Plays", value: formatCount(all.sessions) },
    { label: "Total time", value: formatDuration(all.total_seconds) },
    { label: "Finished it", value: formatPct(all.completion_pct, 0) },
  ]

  // ----- modules -----
  const lines = sortLines(buildLines(data.modules), "most")
  const cap = options.includeAllModules ? LIMITS.modulesAll : LIMITS.modules
  const moduleRows = lines.slice(0, cap).map((l) => ({
    name: nameOf(l.module.processed_module_id, l.module.module_title),
    type: l.format,
    plays: l.plays,
    learners: l.learners,
    finished: formatPct(l.finished, 0),
    played: l.played,
    reached: l.reached,
    tried: formatPct(l.tried, 0),
  }))
  const moduleNote = lines.length > cap
    ? `Showing the ${formatCount(cap)} most played of ${formatCount(lines.length)} lines (one per module and type). The page's CSV export lists all of them.`
    : null

  // ----- when people listen -----
  const values = Array.from({ length: 7 }, () => Array.from({ length: 24 }, () => 0))
  let heatTotal = 0
  for (const c of data.peak_times) {
    if (c.dow < 1 || c.dow > 7 || c.hour < 0 || c.hour > 23) continue
    values[c.dow - 1][c.hour] += c.sessions
    heatTotal += c.sessions
  }
  let heatMax = 0
  let busiest: string | null = null
  values.forEach((row, d) => row.forEach((v, h) => {
    if (v > heatMax) { heatMax = v; busiest = `${DAY_LABELS[d]} ${hourLabel(h)} with ${plural(v, "play")}` }
  }))

  // ----- languages -----
  const groups = groupLanguages(data.languages)
  const langTotal = groups.reduce((n, g) => n + g.plays, 0)
  const langRows = groups.slice(0, LIMITS.languages).map((g) => ({
    label: languageLabel(g.language),
    plays: g.plays,
    share: langTotal > 0 ? (g.plays / langTotal) * 100 : 0,
    podcast: g.podcast ? `${PODCAST_LABEL}: ${plural(g.podcast.sessions, "play")}, ${formatPct(g.podcast.avg_watched_pct, 0)} actually played` : "",
    video: g.video ? `${VIDEO_LABEL}: ${plural(g.video.sessions, "play")}, ${formatPct(g.video.avg_watched_pct, 0)} actually played` : "",
  }))

  // ----- quiz results -----
  const tracked = data.outcomes
    .map((o) => ({ o, n: o.groups.podcast_only.learners + o.groups.video_only.learners + o.groups.both.learners }))
    .filter((x) => x.n > 0)
    .sort((a, b) => b.n - a.n || (a.o.module_title ?? "").localeCompare(b.o.module_title ?? ""))
  const quizCap = options.includeAllModules ? LIMITS.quizAll : LIMITS.quiz
  const quizRows = tracked.slice(0, quizCap).map(({ o }) => ({
    module: nameOf(o.processed_module_id, o.module_title),
    cells: (["podcast_only", "video_only", "both", "neither"] as const).map((k) => {
      const g = o.groups[k]
      if (g.learners === 0) return "–"
      const head = plural(g.learners, "learner")
      if (g.quizzed === 0) return `${head}\nno quiz taken yet`
      return `${head}\n${formatPct(g.pass_rate, 0)} passed of ${formatCount(g.quizzed)}${g.quizzed < LOW_SAMPLE ? "\nsmall group" : ""}`
    }),
  }))

  // ----- not played yet -----
  const unCap = options.includeAllModules ? LIMITS.unplayedAll : LIMITS.unplayed
  const unRows = data.unconsumed.slice(0, unCap).map((u) => ({
    module: nameOf(u.processed_module_id, u.module_title, true),
    availableAs: [u.has_podcast ? PODCAST_LABEL : "", u.has_video ? VIDEO_LABEL : ""].filter(Boolean).join(" and ") || "–",
    openers: formatCount(u.openers),
  }))

  // ----- highlights (facts only, never causes) -----
  const highlights: string[] = []
  highlights.push(`${plural(all.learners, "learner")} played a podcast or video ${plural(all.sessions, "time")}, ${formatDuration(all.total_seconds)} in total.`)
  if (podcast.sessions > 0 && video.sessions > 0 && podcast.completion_pct !== null && video.completion_pct !== null) {
    const p = Math.round(podcast.completion_pct)
    const v = Math.round(video.completion_pct)
    highlights.push(Math.abs(p - v) < 1
      ? `Podcasts and explainer videos were finished at a similar rate (${p}% and ${v}% of learners).`
      : v > p
        ? `Explainer videos were finished more often than podcasts (${v}% against ${p}% of learners).`
        : `Podcasts were finished more often than explainer videos (${p}% against ${v}% of learners).`)
  }
  const top = lines[0]
  if (top) highlights.push(`Most played: "${nameOf(top.module.processed_module_id, top.module.module_title)}" (${typeLabel(top.format).toLowerCase()}), ${plural(top.plays, "play")}.`)
  const skip = sortLines(lines.filter((l) => l.plays >= 5), "skipped")[0]
  if (skip && skip.gap >= 20 && skip.played !== null && skip.reached !== null) {
    highlights.push(`People skip ahead in "${nameOf(skip.module.processed_module_id, skip.module.module_title)}" (${typeLabel(skip.format).toLowerCase()}): they played ${Math.round(skip.played)}% of it but got as far as ${Math.round(skip.reached)}%.`)
  }
  if (busiest) highlights.push(`Busiest time: ${busiest} (time zone: ${tzLabel}).`)
  if (data.unconsumed.length > 0) highlights.push(`${plural(data.unconsumed.length, "module")} with a podcast or video ${data.unconsumed.length === 1 ? "was" : "were"} not played at all in this period.`)

  // ----- data notes -----
  const surfaces = data.health.by_surface ?? []
  const surfaceTotal = surfaces.reduce((n, s) => n + s.sessions, 0)
  const hrs = hoursSince(data.health.last_received_at, now)
  const dataNotes = {
    lastPlay: data.health.last_received_at
      ? `${relativeTime(data.health.last_received_at, now)} (${formatDateTimeTz(data.health.last_received_at, tz)})`
      : "Nothing recorded yet",
    recordingStarted: data.meta.tracking_started_at ? formatDateTz(data.meta.tracking_started_at, tz) : "–",
    platforms: surfaces.map((s) => ({ label: platformLabel(s.surface), plays: s.sessions, share: surfaceTotal ? (s.sessions / surfaceTotal) * 100 : 0 })),
    stale: hrs !== null && hrs > 48 ? "No new plays have been recorded for more than 2 days, so recent activity may be missing." : null,
  }

  const warnings: string[] = []
  if (!data.meta.exclude_internal) warnings.push("Our own team's accounts are included, so test plays may be counted. Turn on \"Leave out our own team's accounts\" before sharing this report.")
  if (companyId === "all" && names) warnings.push("This covers all companies and shows module names, so names from different companies will appear. Do not send it to a single client.")
  if (dataNotes.stale) warnings.push(dataNotes.stale)

  return {
    title: "Learning content engagement report",
    subtitle: "Podcasts and explainer videos",
    period,
    generatedAt: formatDateTimeTz(now.toISOString(), tz),
    scope,
    kpis,
    highlights,
    compare: compareRows(data.summary).map(({ label, podcast: p, video: v, both, strong }) => ({ label, podcast: p, video: v, both, strong })),
    groups: [
      { label: TERMS.finished.label, podcast: podcast.completion_pct, video: video.completion_pct },
      { label: TERMS.actuallyPlayed.label, podcast: podcast.avg_watched_pct, video: video.avg_watched_pct },
      { label: TERMS.gotAsFar.label, podcast: podcast.avg_progress_pct, video: video.avg_progress_pct },
    ],
    trend: buildTrend(data),
    heat: { values, max: heatMax, total: heatTotal, busiest, zoneLabel: tzLabel },
    languages: { rows: langRows, hidden: Math.max(0, groups.length - LIMITS.languages) },
    modules: { rows: moduleRows, total: lines.length, note: moduleNote },
    quiz: {
      rows: quizRows,
      total: tracked.length,
      note: tracked.length > quizCap ? `Showing ${quizCap} of ${tracked.length} modules.` : null,
    },
    unplayed: {
      rows: unRows,
      total: data.unconsumed.length,
      note: data.unconsumed.length > unCap ? `Showing ${unCap} of ${data.unconsumed.length} modules.` : null,
    },
    dataNotes,
    glossary: [
      { term: TERMS.play.label, text: TERMS.play.hint },
      { term: TERMS.learners.label, text: TERMS.learners.hint },
      { term: TERMS.finished.label, text: TERMS.finished.hint },
      { term: TERMS.actuallyPlayed.label, text: TERMS.actuallyPlayed.hint },
      { term: TERMS.gotAsFar.label, text: TERMS.gotAsFar.hint },
      { term: TERMS.tried.label, text: TERMS.tried.hint },
      { term: TERMS.openedBy.label, text: TERMS.openedBy.hint },
      { term: "Small group", text: `Fewer than ${LOW_SAMPLE} quiz-takers, so a few people can swing the percentage.` },
      { term: "Quiz results", text: "Learners are grouped by what they played before their latest quiz attempt. This is a comparison, not proof: learners choose what to play. \"Neither\" means they opened the module but did not play its podcast or video." },
    ],
    warnings,
  }
}
