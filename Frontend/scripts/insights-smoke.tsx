/* Smoke test for the developer insights page. Run:
   npx tsx --tsconfig tsconfig.json scripts/insights-smoke.tsx */
import React from "react"
import { renderToStaticMarkup } from "react-dom/server"

import { AccessDenied, accessDeniedText, extractDeniedCode } from "@/components/developer-insights/AccessDenied"
import { CompareTable } from "@/components/developer-insights/CompareTable"
import { ExportReport } from "@/components/developer-insights/ExportReport"
import { FilterBar } from "@/components/developer-insights/FilterBar"
import { HealthStrip } from "@/components/developer-insights/HealthStrip"
import { InsightsSkeleton } from "@/components/developer-insights/InsightsSkeleton"
import { LanguageSection } from "@/components/developer-insights/LanguageSection"
import { MeasureNote } from "@/components/developer-insights/MeasureNote"
import { ModulesSection, buildLines, sortLines } from "@/components/developer-insights/ModulesSection"
import { groupLanguages } from "@/components/developer-insights/LanguageSection"
import { DrilldownBody, DrilldownSkeleton } from "@/components/developer-insights/ModuleDrilldown"
import { OutcomesSection } from "@/components/developer-insights/OutcomesSection"
import { PeakTimesSection, buildPeakGrid } from "@/components/developer-insights/PeakTimesSection"
import { TrendSection, pivotDaily } from "@/components/developer-insights/TrendSection"
import { UnconsumedSection } from "@/components/developer-insights/UnconsumedSection"
import type {
  ContentInsights, FormatStats, InsightsFilters, ModuleDetail, ModuleRow, OutcomeGroup, SummaryStats,
} from "@/components/developer-insights/types"
import { CSV_BOM, csvCell, csvFilename, toCsv } from "@/lib/insights-csv"
import { formatDateRange, formatMinutes, hoursSince, languageLabel, perDayAvg, relativeTime, shortDay, staleLabel } from "@/lib/insights-format"
import { platformLabel, typeLabel } from "@/lib/insights-terms"
import { DEFAULT_QUERY, parseQuery, serializeQuery, toApiParams, validateRange } from "@/lib/insights-query"

let failures = 0
let checks = 0
function ok(cond: unknown, name: string) {
  checks++
  if (!cond) { failures++; console.error("FAIL:", name) }
}
const html = (el: React.ReactElement) => renderToStaticMarkup(el)

// ---------- fixtures ----------
const fmt = (o: Partial<FormatStats> = {}): FormatStats => ({
  learners: 10, sessions: 25, total_seconds: 5400, avg_seconds: 216, avg_seconds_per_learner: 540,
  avg_progress_pct: 80, avg_watched_pct: 62.5, completion_pct: 40, completed_learners: 4,
  avg_content_seconds: 600, reach_pct: 55, ...o,
})
const sum = (o: Partial<SummaryStats> = {}): SummaryStats => ({
  sessions: 40, learners: 12, total_seconds: 7200, avg_seconds: 180, avg_progress_pct: 70, avg_watched_pct: 55, completion_pct: 33.3, ...o,
})
const grp = (o: Partial<OutcomeGroup> = {}): OutcomeGroup => ({ learners: 20, quizzed: 15, passed: 12, pass_rate: 80, avg_score_pct: 72, ...o })

const modules: ModuleRow[] = [
  { processed_module_id: "m1", module_title: "Fire safety", openers: 20, podcast: fmt(), video: fmt({ reach_pct: 30 }), total_sessions: 50, total_seconds: 10800 },
  { processed_module_id: "m2", module_title: null, openers: 0, podcast: fmt({ reach_pct: null, avg_watched_pct: null }), video: null, total_sessions: 3, total_seconds: 100 },
  { processed_module_id: "m3", module_title: '=HYPERLINK("x")', openers: 5, podcast: null, video: fmt({ learners: 1 }), total_sessions: 1, total_seconds: 10 },
]

const rich: ContentInsights = {
  meta: {
    days: 30, from: "2026-11-29T00:00:00Z", to: "2026-12-29T00:00:00Z", custom_range: false, company_id: null, surface: null,
    language: null, exclude_internal: true, timezone: "Asia/Kolkata", generated_at: "2026-12-29T05:00:00Z", tracking_started_at: "2026-12-01T00:00:00Z",
  },
  summary: { podcast: sum(), video: sum({ learners: 0, sessions: 0, avg_seconds: null, completion_pct: null }), all: sum() },
  modules,
  peak_times: [
    { dow: 1, hour: 13, content_type: "podcast", sessions: 4, learners: 3, watched_seconds: 1200 },
    { dow: 1, hour: 13, content_type: "video", sessions: 2, learners: 2, watched_seconds: 600 },
    { dow: 7, hour: 0, content_type: "video", sessions: 1, learners: 1, watched_seconds: 30 },
    { dow: 9, hour: 30, content_type: "video", sessions: 99, learners: 1, watched_seconds: 99 }, // invalid, ignored
  ],
  weekday_counts: { "1": 5, "2": 4, "3": 4, "4": 4, "5": 4, "6": 4, "7": 0 },
  outcomes: [
    { processed_module_id: "m1", module_title: "Fire safety", groups: { podcast_only: grp({ quizzed: 4, pass_rate: 50 }), video_only: grp(), both: grp({ learners: 0, quizzed: 0, passed: 0, pass_rate: null, avg_score_pct: null }), neither: grp({ quizzed: 0 }) } },
    { processed_module_id: "m2", module_title: null, groups: { podcast_only: grp({ learners: 0 }), video_only: grp({ learners: 0 }), both: grp({ learners: 0 }), neither: grp() } },
  ],
  languages: [
    { language: "en", content_type: "podcast", learners: 8, sessions: 20, total_seconds: 4000, avg_watched_pct: 60 },
    { language: "hinglish", content_type: "video", learners: 2, sessions: 3, total_seconds: 300, avg_watched_pct: null },
  ],
  unconsumed: [
    { processed_module_id: "u1", module_title: "Unplayed module", has_podcast: true, has_video: false, openers: 7 },
    { processed_module_id: "u2", module_title: null, has_podcast: true, has_video: true, openers: 0 },
  ],
  daily: [
    { day: "2026-12-27", content_type: "podcast", sessions: 5, learners: 3, total_seconds: 100 },
    { day: "2026-12-27", content_type: "video", sessions: 2, learners: 2, total_seconds: 50 },
    { day: "2026-12-28", content_type: "podcast", sessions: 1, learners: 1, total_seconds: 10 },
  ],
  health: {
    last_received_at: "2026-12-26T00:00:00Z",
    per_day: [{ day: "2026-12-27", sessions: 7 }, { day: "2026-12-28", sessions: 0 }],
    by_surface: [{ surface: "web", sessions: 30 }, { surface: "mobile", sessions: 10 }],
    by_app_version: [{ surface: "mobile", app_version: "1.4.0", sessions: 8 }, { surface: "web", app_version: null, sessions: 30 }],
  },
}
const empty: ContentInsights = {
  ...rich,
  summary: { podcast: sum({ sessions: 0, learners: 0, avg_seconds: null, avg_progress_pct: null, avg_watched_pct: null, completion_pct: null, total_seconds: 0 }), video: sum({ sessions: 0, learners: 0, total_seconds: 0 }), all: sum({ sessions: 0, learners: 0, total_seconds: 0, avg_seconds: null }) },
  modules: [], peak_times: [], weekday_counts: {}, outcomes: [], languages: [], unconsumed: [], daily: [],
  health: { last_received_at: null, per_day: [], by_surface: [], by_app_version: [] },
  meta: { ...rich.meta, tracking_started_at: null },
}
const NOW = new Date("2026-12-29T06:00:00Z")

// ---------- sections: rich ----------
let out = html(<CompareTable data={rich} />)
ok(out.includes("Podcast vs explainer video") && out.includes("Both together"), "compare table heading and columns")
ok(out.includes("Actually played") && out.includes("How far they got"), "compare table shows both depth numbers")
ok(out.includes("Time per learner") && out.includes("Finished it") && out.includes("Average length of a play"), "compare table learner-level labels")
ok(out.includes("<table") && out.includes('scope="row"') && out.includes('scope="col"'), "compare table is a real table")
ok(out.includes("2h 00m") && out.includes("33%") && out.includes("3m 00s"), "compare table formats values (time, percent, average play)")

out = html(<TrendSection daily={rich.daily} />)
ok(out.includes("Plays over time") && out.includes("Plays") && out.includes("Learners"), "trend heading and toggles")
out = html(<TrendSection daily={[]} />)
ok(out.includes("Nothing was played in this time period."), "trend empty state")
ok(pivotDaily(rich.daily, "sessions").length === 2 && pivotDaily(rich.daily, "sessions")[0].video === 2, "pivotDaily")
ok(shortDay("2026-12-29") === "29 Dec", "shortDay")

out = html(<ModulesSection modules={modules} onSelectModule={() => {}} />)
ok(out.includes(">Modules<") && out.includes("Most played") && out.includes("Least played") && out.includes("Most skipped ahead"), "modules heading and sorts")
ok(out.includes("Untitled module"), "untitled module fallback")
ok(out.includes("Tried it") && out.includes("Finished it") && out.includes("Actually played") && out.includes("How far they got"), "modules columns")
ok(out.includes("<button") && out.includes("Fire safety"), "module title is a button")
ok(out.includes("Podcast") && out.includes("Explainer video"), "modules show the type of each line")
ok(html(<ModulesSection modules={[]} />).includes("Nothing was played"), "modules empty state")
{
  const lines = buildLines(modules)
  ok(lines.length === 4, "one line per module and type")
  const most = sortLines(lines, "most").map((l) => l.plays)
  ok(most.every((v, i) => i === 0 || most[i - 1] >= v), "sort: most played first")
  const least = sortLines(lines, "least").map((l) => l.plays)
  ok(least.every((v, i) => i === 0 || least[i - 1] <= v), "sort: least played first")
  const gap = sortLines(lines, "skipped").map((l) => l.gap)
  ok(gap.every((v, i) => i === 0 || gap[i - 1] >= v), "sort: most skipped ahead first")
  const g = buildLines([{ ...modules[0], podcast: fmt({ avg_progress_pct: 90, avg_watched_pct: 30 }), video: null }])[0]
  ok(g.gap === 60, "skipped-ahead gap = how far they got minus actually played")
}

out = html(<UnconsumedSection rows={rich.unconsumed} />)
ok(out.includes("Not played yet") && out.includes("Unplayed module") && out.includes("Podcast") && out.includes("nobody played it"), "unconsumed section")
ok(html(<UnconsumedSection rows={[]} />).includes("Every module with a podcast or video was played"), "unconsumed empty state")

out = html(<LanguageSection rows={rich.languages} />)
ok(out.includes("Languages") && out.includes("Hindi (Hinglish)"), "language section")
ok(html(<LanguageSection rows={[]} />).includes("Nothing was played in this time period."), "language empty state")
ok(groupLanguages(rich.languages)[0].language === "en" && groupLanguages(rich.languages)[0].plays === 20, "languages grouped and busiest first")

out = html(<PeakTimesSection cells={rich.peak_times} weekdayCounts={rich.weekday_counts} timezone="Asia/Kolkata" timezoneLabel="India (IST)" />)
ok(out.includes("When people listen and watch") && out.includes("India (IST)"), "peak heading has tz")
ok(out.includes('aria-label="Mon 13:00, 6 plays"'), "peak cell aria-label")
ok(out.includes("sr-only") && out.includes("<caption>"), "peak sr-only table")
ok(out.includes("Minutes played") && out.includes("Average per day"), "peak toggles")
ok(html(<PeakTimesSection cells={[]} weekdayCounts={{}} timezone="UTC" />).includes("Nothing was played in this time period."), "peak empty state")

out = html(<OutcomesSection outcomes={rich.outcomes} />)
ok(out.includes("Podcast, video and quiz results"), "outcomes heading")
ok(out.includes(">Small group<"), "small-group badge")
ok(out.includes("A comparison, not proof") && out.includes("did not play a podcast or video"), "outcomes caption")
ok(out.includes("Also show 1 module"), "inactive switch")
ok(html(<OutcomesSection outcomes={[]} />).includes("No module had a podcast or video played"), "outcomes empty state")
const noLow = html(<OutcomesSection outcomes={[{ ...rich.outcomes[0], groups: { podcast_only: grp(), video_only: grp(), both: grp(), neither: grp() } }]} />)
ok(!noLow.includes(">Small group<"), "no small-group badge at n>=10")

out = html(<HealthStrip health={rich.health} meta={rich.meta} now={NOW} />)
ok(out.includes("Last play recorded") && out.includes("3 days ago"), "health relative time")
ok(out.includes("Nothing new for 3 days"), "stale hint shown (>48h)")
ok(out.includes("By app version") && out.includes("unknown"), "health versions")
ok(out.includes("Recording started"), "health tracking start")
out = html(<HealthStrip health={{ ...rich.health, last_received_at: "2026-12-29T05:30:00Z" }} meta={rich.meta} now={NOW} />)
ok(!out.includes("Nothing new for"), "no stale hint when fresh")
out = html(<HealthStrip health={empty.health} meta={empty.meta} now={NOW} />)
ok(out.includes("Nothing recorded yet") && !out.includes("Nothing new for"), "health empty")

const filters: InsightsFilters = {
  companies: [{ company_id: "11111111-1111-1111-1111-111111111111", name: "Acme" }], days: [7, 30, 90], surfaces: ["web", "mobile"],
  languages: ["en", "hinglish"], timezones: [{ id: "Asia/Kolkata", label: "India (IST)" }, { id: "UTC", label: "UTC" }],
  default_timezone: "Asia/Kolkata", max_range_days: 365,
}
out = html(<FilterBar filters={filters} query={DEFAULT_QUERY} onChange={() => {}} />)
ok(out.includes("Leave out our own team") && out.includes("Time zone") && out.includes("Language") && out.includes("Company"), "filter bar labels")
out = html(<FilterBar filters={null} query={{ ...DEFAULT_QUERY, dateFrom: "2026-12-01", dateTo: "2026-12-10" }} onChange={() => {}} />)
ok(out.includes('type="date"') && out.includes("2026-12-01"), "filter bar custom range inputs")

const detail: ModuleDetail = {
  processed_module_id: "m1", module_title: "Fire safety", meta: rich.meta,
  by_format: [{ content_type: "podcast", learners: 5, sessions: 9, total_seconds: 900, avg_watched_pct: 50, avg_progress_pct: 70, completion_pct: null }],
  languages: rich.languages, surfaces: [{ surface: "web", content_type: "podcast", sessions: 5, learners: 3 }],
  daily: rich.daily, hours: [{ hour: 13, content_type: "podcast", sessions: 4 }],
}
out = html(<DrilldownBody detail={detail} />)
ok(out.includes("Podcast vs explainer video") && out.includes("Languages") && out.includes("Where it was played") && out.includes("Plays per day") && out.includes("Plays by hour"), "drilldown sections")
out = html(<DrilldownBody detail={{ ...detail, by_format: [], languages: [], surfaces: [], daily: [], hours: [] }} />)
ok(out.includes("This module was not played in this time period.") && out.includes("No plays in this time period."), "drilldown empty")
ok(html(<DrilldownSkeleton />).includes('aria-busy="true"'), "drilldown skeleton")

out = html(<InsightsSkeleton />)
ok(out.includes('role="status"') && out.includes('aria-busy="true"'), "skeleton a11y attrs")
ok(out.includes("Loading insights"), "skeleton text")
ok(html(<MeasureNote />).includes("How this is measured") && html(<MeasureNote />).includes("A quick example") && html(<MeasureNote />).includes("Tried it") && html(<MeasureNote />).includes("90%"), "measure note updated")

// ---------- access denied ----------
ok(html(<AccessDenied code="not_developer" onHome={() => {}} />).includes("Developer role"), "denied not_developer")
ok(html(<AccessDenied code="email_unverified" onHome={() => {}} />).includes("verify your email address"), "denied email_unverified")
ok(html(<AccessDenied code="not_internal_domain" onHome={() => {}} />).includes("own team"), "denied not_internal_domain")
ok(html(<AccessDenied code={null} onHome={() => {}} />).includes("only for authorised members"), "denied generic")
ok(html(<AccessDenied code="x" onHome={() => {}} />).includes("Go back"), "denied go back button")
ok(extractDeniedCode({ detail: { code: "not_developer", message: "m" } }) === "not_developer", "extract code")
ok(extractDeniedCode({ detail: "Forbidden" }) === null && extractDeniedCode(null) === null && extractDeniedCode(5) === null, "extract code malformed")
ok(accessDeniedText(undefined).length > 0, "denied text default")

// ---------- CSV ----------
ok(csvCell("plain") === "plain", "csv plain")
ok(csvCell('a"b') === '"a""b"', "csv quotes")
ok(csvCell("a,b") === '"a,b"', "csv comma")
ok(csvCell("a\nb") === '"a\nb"', "csv newline")
ok(csvCell("=1+1") === "'=1+1" && csvCell("+1") === "'+1" && csvCell("-1") === "'-1" && csvCell("@x") === "'@x", "csv formula injection")
ok(csvCell("\tx") === "'\tx", "csv tab injection")
ok(csvCell("\rx") === "\"'\rx\"", "csv CR injection quoted")
ok(csvCell('=HYPERLINK("a","b")') === `"'=HYPERLINK(""a"",""b"")"`, "csv injection plus quoting")
ok(csvCell(null) === "" && csvCell(undefined) === "" && csvCell(NaN) === "", "csv null/NaN")
ok(csvCell(0) === "0" && csvCell(12.5) === "12.5", "csv numbers")
ok(toCsv(["a", "b"], [[1, "x,y"]]) === 'a,b\r\n1,"x,y"\r\n', "toCsv shape")
ok(CSV_BOM === "\uFEFF", "csv BOM")
ok(csvFilename("Peak Times", new Date("2026-12-29T10:00:00Z")) === "insights-peak-times-2026-12-29.csv", "csv filename")

// ---------- query helpers ----------
const sp = (s: string) => new URLSearchParams(s)
ok(JSON.stringify(parseQuery(sp(""))) === JSON.stringify(DEFAULT_QUERY), "parse empty = defaults")
let q = parseQuery(sp("company=11111111-1111-1111-1111-111111111111&days=90&platform=web&language=en&internal=1&tz=UTC"))
ok(q.companyId.startsWith("1111") && q.days === 90 && q.surface === "web" && q.language === "en" && !q.excludeInternal && q.tz === "UTC", "parse all params")
q = parseQuery(sp("company=nope&days=15&platform=tv&tz=Not/AZone&internal=0&from=2026-12-10&to=2026-12-01"))
ok(q.companyId === "all" && q.days === 30 && q.surface === "all" && q.tz === "Asia/Kolkata" && q.excludeInternal && q.dateFrom === null, "parse invalid falls back")
q = parseQuery(sp("from=2026-12-01&to=2026-12-10"))
ok(q.dateFrom === "2026-12-01" && q.dateTo === "2026-12-10", "parse custom range")
ok(parseQuery(sp("from=2026-12-01")).dateFrom === null, "parse only-from ignored")
ok(parseQuery(sp("from=2026-02-31&to=2026-03-01")).dateFrom === null, "parse impossible date ignored")
ok(parseQuery(sp("from=2024-01-01&to=2026-12-01")).dateFrom === null, "parse over max range ignored")
ok(parseQuery(sp("days=14"), { presets: [14, 30] }).days === 14, "parse custom presets")
ok(serializeQuery(DEFAULT_QUERY).toString() === "", "serialize defaults = empty")
const rt = parseQuery(serializeQuery({ ...DEFAULT_QUERY, days: 7, surface: "mobile", language: "hinglish", excludeInternal: false, tz: "UTC" }))
ok(rt.days === 7 && rt.surface === "mobile" && rt.language === "hinglish" && !rt.excludeInternal && rt.tz === "UTC", "serialize round trip")
ok(serializeQuery({ ...DEFAULT_QUERY, dateFrom: "2026-12-01", dateTo: "2026-12-10", days: 7 }).toString() === "from=2026-12-01&to=2026-12-10", "serialize custom drops days")
let api = toApiParams(DEFAULT_QUERY)
ok(api.get("days") === "30" && api.get("exclude_internal") === "true" && api.get("tz") === "Asia/Kolkata" && !api.has("company_id") && !api.has("surface") && !api.has("language"), "api params default")
api = toApiParams({ ...DEFAULT_QUERY, companyId: "c1", surface: "web", language: "en", excludeInternal: false, dateFrom: "2026-12-01", dateTo: "2026-12-10" })
ok(api.get("company_id") === "c1" && api.get("surface") === "web" && api.get("language") === "en" && api.get("exclude_internal") === "false" && api.get("date_from") === "2026-12-01" && api.get("date_to") === "2026-12-10" && !api.has("days"), "api params full")
ok(validateRange("2026-12-10", "2026-12-01") !== null && validateRange("2026-12-01", "2026-12-01") === null && validateRange("", "2026-12-01") !== null && validateRange("2026-01-01", "2026-12-31", 30) !== null, "validateRange")

// ---------- math ----------
ok(perDayAvg(10, 1, { "1": 5 }) === 2, "avg per day")
ok(perDayAvg(10, 7, { "7": 0 }) === 0 && perDayAvg(10, 3, {}) === 0 && perDayAvg(10, 3, undefined) === 0, "avg per day zero divisor")
const g = buildPeakGrid(rich.peak_times, "both", "sessions", "avg", rich.weekday_counts)
ok(Math.abs(g.values[0][13] - 6 / 5) < 1e-9 && g.values[6][0] === 0, "peak grid avg per day (zero weekday count guarded)")
const gm = buildPeakGrid(rich.peak_times, "both", "minutes", "total", rich.weekday_counts)
ok(Math.abs(gm.values[0][13] - 30) < 1e-9, "peak grid minutes")
ok(buildPeakGrid(rich.peak_times, "video", "sessions", "total", rich.weekday_counts).values[0][13] === 2, "peak grid video filter")
ok(formatMinutes(90) === "1.5 min" && formatMinutes(null) === "–", "formatMinutes")

// ---------- relative time ----------
ok(relativeTime("2026-12-29T05:59:40Z", NOW) === "just now", "rel just now")
ok(relativeTime("2026-12-29T05:55:00Z", NOW) === "5 minutes ago", "rel minutes")
ok(relativeTime("2026-12-29T05:00:00Z", NOW) === "1 hour ago", "rel hour")
ok(relativeTime("2026-12-28T06:00:00Z", NOW) === "24 hours ago", "rel 24h")
ok(relativeTime("2026-12-26T06:00:00Z", NOW) === "3 days ago", "rel days")
ok(relativeTime(null, NOW) === "never" && relativeTime("garbage", NOW) === "never", "rel invalid")
ok(relativeTime("2026-12-30T06:00:00Z", NOW) === "just now", "rel future clamps")
ok(hoursSince("2026-12-27T06:00:00Z", NOW) === 48 && staleLabel(50) === "2 days" && staleLabel(30) === "30 hours", "hoursSince/staleLabel")

// ---------- plain language: nothing a non-technical manager would not understand ----------
{
  const everything = [
    html(<CompareTable data={rich} />),
    html(<TrendSection daily={rich.daily} />),
    html(<ModulesSection modules={modules} onSelectModule={() => {}} />),
    html(<UnconsumedSection rows={rich.unconsumed} />),
    html(<LanguageSection rows={rich.languages} />),
    html(<PeakTimesSection cells={rich.peak_times} weekdayCounts={rich.weekday_counts} timezone="Asia/Kolkata" timezoneLabel="India (IST)" />),
    html(<OutcomesSection outcomes={rich.outcomes} />),
    html(<HealthStrip health={rich.health} meta={rich.meta} now={NOW} />),
    html(<FilterBar filters={filters} query={DEFAULT_QUERY} onChange={() => {}} />),
    html(<MeasureNote trackingStartedAt="2026-12-01T00:00:00Z" timezone="Asia/Kolkata" timezoneLabel="India (IST)" excludeInternal />),
    html(<DrilldownBody detail={detail} />),
    html(<CompareTable data={empty} />),
  ].join("\n")
  const banned: [RegExp, string][] = [
    [/\bsessions?\b/i, "session"], [/drop-off/i, "drop-off"], [/\bReach\b/, "Reach"],
    [/\bOpeners\b/, "Openers"], [/heatmap/i, "heatmap"], [/\bFormat\b/, "Format"], [/Timezone/, "Timezone"],
    [/\bn=\d/, "n="], [/Low sample/, "Low sample"], [/consumed/i, "consumed"], [/\bAvg\b/, "Avg"],
    [/observational|causal\b/i, "observational/causal"], [/\bpayload\b|\bAPI\b|\bSQL\b/i, "tech terms"],
    [/\bsurface\b/i, "surface"], [/learner-level/i, "learner-level"],
  ]
  const visible = everything.replace(/\s(id|aria-labelledby)="[^"]*"/g, "")   // element ids are not read by anyone
  for (const [re, name] of banned) ok(!re.test(visible), `plain language: no "${name}" anywhere on the page`)

  // the guide explains every term the page uses, from the same glossary
  const guide = html(<MeasureNote />)
  for (const t of ["Play", "Learners", "Total time", "Actually played", "How far they got", "Finished it", "Tried it", "Opened by"]) {
    ok(guide.includes(t), `guide explains "${t}"`)
  }
  ok(guide.includes("Priya") && guide.includes("40%") && guide.includes("100%"), "guide has a worked example")
  ok(html(<MeasureNote trackingStartedAt="2026-12-01T00:00:00Z" timezone="Asia/Kolkata" />).includes("1 Dec 2026"), "guide shows the recording start date")
  ok(html(<MeasureNote excludeInternal />).includes("are left out") && html(<MeasureNote excludeInternal={false} />).includes("are included right now"), "guide reflects the team-accounts switch")
  ok(html(<MeasureNote timezoneLabel="India (IST)" />).includes("India (IST)"), "guide names the selected time zone")

  // every label that has an explanation carries a hover hint
  ok((html(<CompareTable data={rich} />).match(/aria-label="[^"]{20,}"/g) ?? []).length >= 8, "compare table labels carry hover explanations")
  ok(html(<ModulesSection modules={modules} />).includes("kipping ahead"), "modules table explains skipping ahead")

  // friendly names
  ok(languageLabel("hinglish") === "Hindi (Hinglish)" && languageLabel("en") === "English" && languageLabel("zz") === "Zz" && languageLabel("") === "Unknown", "language labels")
  ok(platformLabel("web") === "Website" && platformLabel("mobile") === "Mobile app" && typeLabel("video") === "Explainer video", "platform and type labels")
}

// ---------- export report button ----------
{
  const ctx = { query: DEFAULT_QUERY, filters: null }
  const btn = html(<ExportReport data={rich} {...ctx} />)
  ok(btn.includes("Download report") && !btn.includes('disabled=""'), "export button is shown and enabled with data")
  ok(html(<ExportReport data={rich} {...ctx} disabled />).includes('disabled=""'), "export button is disabled while loading or empty")
  ok(html(<ExportReport data={null} {...ctx} />).includes('disabled=""'), "export button is disabled without data")
}

// ---------- the period shown in the header ----------
ok(formatDateRange("2026-11-29T18:30:00Z", "2026-12-29T10:00:00Z", "Asia/Kolkata") === "30 Nov 2026 – 29 Dec 2026", "a rolling period ends today")
ok(formatDateRange("2026-11-30T18:30:00Z", "2026-12-10T18:30:00Z", "Asia/Kolkata") === "1 Dec 2026 – 10 Dec 2026", "a custom range ends on the last day chosen, not the day after")

console.log(`${checks - failures}/${checks} checks passed`)
if (failures) process.exit(1)
