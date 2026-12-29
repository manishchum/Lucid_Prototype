/* Checks for the PDF report. Run:
   OUT_DIR=<folder for sample PDFs> npx tsx --tsconfig tsconfig.json scripts/insights-report.check.ts */
import fs from "node:fs"
import type { ContentInsights, FormatStats, InsightsFilters, InsightsQuery, ModuleRow, OutcomeGroup } from "@/components/developer-insights/types"
import { LOGO, buildReportPdf, labelIndexes, niceScale, reportFileName } from "@/lib/insights-report/generate"
import { LIMITS, buildReportModel, buildTrend, periodDays } from "@/lib/insights-report/model"
import { mostlyUnreadable, pdfSafe, slug } from "@/lib/insights-report/pdf-text"
import { DEFAULT_QUERY } from "@/lib/insights-query"

let checks = 0, failures = 0
const ok = (c: unknown, name: string) => { checks++; if (!c) { failures++; console.error("FAIL:", name) } }

const fmt = (o: Partial<FormatStats> = {}): FormatStats => ({
  learners: 38, sessions: 71, total_seconds: 21600, avg_seconds: 304, avg_seconds_per_learner: 568, avg_progress_pct: 78, avg_watched_pct: 52.5,
  completion_pct: 41, completed_learners: 16, avg_content_seconds: 600, reach_pct: 62, ...o,
})
const grp = (o: Partial<OutcomeGroup> = {}): OutcomeGroup => ({ learners: 24, quizzed: 18, passed: 14, pass_rate: 78, avg_score_pct: 72, ...o })
const sum = (o: object) => ({ sessions: 140, learners: 64, total_seconds: 88200, avg_seconds: 227, avg_progress_pct: 70, avg_watched_pct: 48, completion_pct: 41, ...o })

function days(n: number, startMs: number) {
  return Array.from({ length: n }, (_, i) => {
    const day = new Date(startMs + i * 86400000).toISOString().slice(0, 10)
    const w = i % 7 >= 5
    const b = w ? 0.15 : 0.65 + 0.35 * Math.sin(i * 1.3)
    return [
      { day, content_type: "podcast" as const, sessions: Math.round(2 + b * 17), learners: 3, total_seconds: 100 },
      { day, content_type: "video" as const, sessions: Math.round(1 + b * 10), learners: 2, total_seconds: 50 },
    ]
  }).flat()
}

const baseModules: ModuleRow[] = [
  { processed_module_id: "m1", module_title: "Fire safety basics", openers: 60, podcast: fmt({ sessions: 96, learners: 71, completion_pct: 58, avg_watched_pct: 62, avg_progress_pct: 80 }), video: fmt({ sessions: 54, learners: 40, reach_pct: 30, avg_watched_pct: 71, completion_pct: 66, avg_progress_pct: 78 }), total_sessions: 150, total_seconds: 10800 },
  { processed_module_id: "m2", module_title: "New joiner orientation", openers: 90, podcast: fmt({ sessions: 81, learners: 66, completion_pct: 71, avg_watched_pct: 74, avg_progress_pct: 88 }), video: null, total_sessions: 81, total_seconds: 9000 },
  { processed_module_id: "m3", module_title: "Handling customer complaints", openers: 41, podcast: fmt({ sessions: 47, learners: 38, completion_pct: 18, avg_watched_pct: 22, avg_progress_pct: 64 }), video: fmt({ sessions: 20, learners: 14, completion_pct: 40, avg_watched_pct: 45, avg_progress_pct: 60 }), total_sessions: 67, total_seconds: 4100 },
  { processed_module_id: "m4", module_title: "Data privacy at work", openers: 75, podcast: null, video: fmt({ sessions: 64, learners: 52, completion_pct: 49, avg_watched_pct: 53, avg_progress_pct: 72 }), total_sessions: 64, total_seconds: 7000 },
]

function dataset(over: Partial<ContentInsights> = {}, n = 30): ContentInsights {
  const startMs = Date.UTC(2026, 10, 30)
  return {
    meta: { days: n, from: new Date(startMs - 5.5 * 3600e3).toISOString(), to: new Date(startMs + n * 86400000 - 5.5 * 3600e3).toISOString(), custom_range: false, company_id: "c1", surface: null, language: null, exclude_internal: true, timezone: "Asia/Kolkata", generated_at: "2026-12-29T10:00:00Z", tracking_started_at: "2026-12-01T00:00:00Z" },
    summary: { podcast: sum({ sessions: 388, learners: 160, total_seconds: 88200, avg_seconds: 227, completion_pct: 41, avg_watched_pct: 48, avg_progress_pct: 70 }), video: sum({ sessions: 224, learners: 133, total_seconds: 60600, avg_seconds: 270, completion_pct: 66, avg_watched_pct: 61, avg_progress_pct: 78 }), all: sum({ sessions: 612, learners: 214, total_seconds: 148800, avg_seconds: 243, completion_pct: 52, avg_watched_pct: 55, avg_progress_pct: 73 }) },
    modules: baseModules,
    peak_times: [{ dow: 1, hour: 13, content_type: "podcast", sessions: 14, learners: 9, watched_seconds: 3600 }, { dow: 2, hour: 10, content_type: "video", sessions: 38, learners: 20, watched_seconds: 9000 }, { dow: 3, hour: 21, content_type: "podcast", sessions: 6, learners: 5, watched_seconds: 1500 }, { dow: 4, hour: 15, content_type: "podcast", sessions: 22, learners: 11, watched_seconds: 4000 }, { dow: 9, hour: 40, content_type: "podcast", sessions: 99, learners: 1, watched_seconds: 9 }],
    weekday_counts: { "1": 5, "2": 5, "3": 4, "4": 4, "5": 4, "6": 4, "7": 4 },
    outcomes: [
      { processed_module_id: "m1", module_title: "Fire safety basics", groups: { podcast_only: grp({ quizzed: 6, pass_rate: 67 }), video_only: grp(), both: grp({ learners: 11 }), neither: grp({ quizzed: 0, learners: 5 }) } },
      { processed_module_id: "m3", module_title: "Handling customer complaints", groups: { podcast_only: grp({ learners: 12, quizzed: 4, pass_rate: 50 }), video_only: grp({ learners: 0 }), both: grp({ learners: 0 }), neither: grp({ learners: 3, quizzed: 2, pass_rate: 100 }) } },
      { processed_module_id: "x", module_title: "Only neither", groups: { podcast_only: grp({ learners: 0 }), video_only: grp({ learners: 0 }), both: grp({ learners: 0 }), neither: grp() } },
    ],
    languages: [{ language: "en", content_type: "podcast", learners: 40, sessions: 240, total_seconds: 9000, avg_watched_pct: 51 }, { language: "en", content_type: "video", learners: 30, sessions: 121, total_seconds: 5000, avg_watched_pct: 62 }, { language: "hinglish", content_type: "podcast", learners: 22, sessions: 130, total_seconds: 4000, avg_watched_pct: 55 }, { language: "hinglish", content_type: "video", learners: 20, sessions: 90, total_seconds: 3000, avg_watched_pct: 66 }, { language: "bengali", content_type: "podcast", learners: 4, sessions: 18, total_seconds: 500, avg_watched_pct: 40 }],
    unconsumed: [{ processed_module_id: "u1", module_title: "Workplace harassment awareness", has_podcast: true, has_video: true, openers: 33 }, { processed_module_id: "u2", module_title: "Anti-bribery policy", has_podcast: false, has_video: true, openers: 12 }, { processed_module_id: "u3", module_title: "Cybersecurity essentials", has_podcast: true, has_video: false, openers: 0 }],
    daily: days(n, startMs),
    health: { last_received_at: "2026-12-29T09:40:00Z", per_day: [], by_surface: [{ surface: "web", sessions: 264 }, { surface: "mobile", sessions: 348 }], by_app_version: [] },
    ...over,
  }
}

const filters: InsightsFilters = { companies: [{ company_id: "c1", name: "Ernst & Young (demo)" }], days: [7, 30, 90], surfaces: ["web", "mobile"], languages: ["en"], timezones: [{ id: "Asia/Kolkata", label: "India (IST)" }, { id: "UTC", label: "UTC" }], default_timezone: "Asia/Kolkata", max_range_days: 365 }
const NOW = new Date("2026-12-29T10:15:00Z")
const opts = { showModuleNames: true, includeAllModules: false, now: NOW }

// ---------- text safety ----------
ok(pdfSafe("Fire – safety “basics” ’s €5") === "Fire – safety “basics” ’s €5", "pdfSafe keeps Latin text, dashes, curly quotes")
ok(pdfSafe("सुरक्षा 101") === "? 101", "pdfSafe replaces Hindi with a single ?")
ok(pdfSafe("a\u0000b\n\tc") === "a b c" && pdfSafe(null) === "" && pdfSafe(undefined) === "", "pdfSafe strips control characters and null")
ok(pdfSafe("😀 Safety") === "? Safety", "pdfSafe handles emoji")
ok(mostlyUnreadable("सुरक्षा प्रशिक्षण", pdfSafe("सुरक्षा प्रशिक्षण")) && !mostlyUnreadable("Safety ट", pdfSafe("Safety ट")), "mostlyUnreadable")
ok(slug("Ernst & Young (demo)") === "ernst-young-demo" && slug("सुरक्षा") === "report", "slug")

// ---------- chart maths ----------
ok(niceScale(0).max === 1 && niceScale(30).max === 30 && niceScale(30).step === 10, "niceScale 30 -> 0..30 step 10")
ok(niceScale(37).max === 40 && niceScale(1).max === 1 && niceScale(0.4).max > 0, "niceScale rounds up and handles tiny values")
ok(JSON.stringify(labelIndexes(30, 6)) === "[0,6,12,17,23,29]" && labelIndexes(3, 6).length === 3 && labelIndexes(0, 6).length === 0, "labelIndexes")

// ---------- logo ----------
{
  const svg = fs.readFileSync(new URL("../public/logo.svg", import.meta.url), "utf8")
  ok(/viewBox="0 0 768 1024"/.test(svg) && LOGO.width === 768 && LOGO.height === 1024, "logo box matches public/logo.svg")
  ok(svg.includes("fill: #6d28d9") && svg.includes("fill: #cbdbf5"), "logo colours match public/logo.svg")
  const rect = (pts: [number, number][]) => ({ minX: Math.min(...pts.map((p) => p[0])), maxX: Math.max(...pts.map((p) => p[0])), minY: Math.min(...pts.map((p) => p[1])), maxY: Math.max(...pts.map((p) => p[1])) })
  const all = [...LOGO.purple, ...LOGO.light].map(rect)
  ok(all.every((r) => r.minX >= 0 && r.maxX <= 768 && r.minY >= 0 && r.maxY <= 1024) && LOGO.purple.length === 2 && LOGO.light.length === 1, "logo shapes sit inside the box")
}

// ---------- trend ----------
{
  const d = dataset()
  const days30 = periodDays(d.meta.from, d.meta.to, d.meta.timezone)
  ok(days30.length === 30 && days30[0] === "2026-11-30" && days30[29] === "2026-12-29", "periodDays covers every local day")
  const t = buildTrend(d)
  ok(!t.weekly && t.points.length === 30, "30 days stay daily")
  const sparse = buildTrend(dataset({ daily: [{ day: "2026-12-05", content_type: "podcast", sessions: 4, learners: 2, total_seconds: 1 }] }))
  ok(sparse.points.length === 30 && sparse.points.filter((p) => p.podcast > 0).length === 1, "days without plays are drawn as empty bars")
  const t90 = buildTrend(dataset({}, 90))
  ok(t90.weekly && t90.points.length === Math.ceil(90 / 7), "90 days become weekly bars")
  ok(t90.points.reduce((n, p) => n + p.podcast + p.video, 0) === dataset({}, 90).daily.reduce((n, r) => n + r.sessions, 0), "weekly bars keep the total")
}

// ---------- model ----------
const query: InsightsQuery = { ...DEFAULT_QUERY, companyId: "c1" }
{
  const m = buildReportModel(dataset(), query, filters, { ...opts, preparedFor: "Acme Ventures" })
  ok(m.scope.find((s) => s.label === "Company")?.value === "Ernst & Young (demo)", "company name in scope")
  ok(m.scope.find((s) => s.label === "Prepared for")?.value === "Acme Ventures", "prepared for shown")
  ok(m.scope.find((s) => s.label === "Our own team's accounts")?.value === "Left out", "team accounts left out is stated")
  ok(m.kpis.map((k) => k.value).join("|") === "214|612|41h 20m|52%", "headline numbers")
  ok(m.highlights[0].startsWith("214 learners played a podcast or video 612 times"), "highlight 1")
  ok(m.highlights.some((h) => h.includes("Explainer videos were finished more often than podcasts (66% against 41%")), "highlight: videos finished more often")
  ok(m.highlights.some((h) => h.startsWith("Most played:") && h.includes("Fire safety basics")), "highlight: most played")
  ok(m.highlights.some((h) => h.includes("skip ahead in \"Handling customer complaints\"") && h.includes("22%") && h.includes("64%")), "highlight: skipping ahead")
  ok(m.highlights.some((h) => h.includes("Busiest time: Tue 10:00 with 38 plays")), "highlight: busiest time (invalid cell ignored)")
  ok(m.highlights.some((h) => h.startsWith("3 modules with a podcast or video were not played")), "highlight: not played")
  ok(!m.highlights.join(" ").match(/because|caused|leads to|improv/i), "highlights state facts, never causes")
  ok(m.compare.length === 8 && m.compare[5].label === "Finished it" && m.compare[5].strong, "comparison rows")
  ok(m.heat.total === 80 && m.heat.max === 38, "heat grid ignores impossible cells")
  ok(m.modules.rows.length === 6 && m.modules.rows[0].name === "Fire safety basics" && m.modules.note === null, "module lines (one per module and type)")
  ok(m.quiz.rows.length === 2 && m.quiz.rows[0].cells[0].includes("67% passed of 6") && m.quiz.rows[0].cells[0].includes("small group") && m.quiz.rows[0].cells[3].includes("no quiz taken yet"), "quiz rows and small-group marking")
  ok(m.languages.rows[0].label === "English" && Math.round(m.languages.rows[0].share) === 60, "languages")
  ok(m.warnings.length === 0, "no warnings for a clean single-company report")
}
{
  const allCompanies = () => dataset({ meta: { ...dataset().meta, company_id: null } })
  const m = buildReportModel(allCompanies(), { ...DEFAULT_QUERY }, filters, opts)
  ok(m.warnings.some((w) => w.includes("all companies")) && m.scope.find((s) => s.label === "Company")?.value === "All companies", "warns when all companies show module names")
  const hidden = buildReportModel(allCompanies(), { ...DEFAULT_QUERY }, filters, { ...opts, showModuleNames: false })
  const blob = JSON.stringify([hidden.modules, hidden.quiz, hidden.unplayed, hidden.highlights])
  ok(!/Fire safety|orientation|complaints|privacy|harassment|bribery|Cybersecurity/i.test(blob), "module names are removed everywhere when hidden")
  ok(hidden.modules.rows[0].name === "Module 1" && hidden.unplayed.rows[0].module.startsWith("Not played:"), "hidden names become Module n")
  ok(hidden.warnings.length === 0, "no names warning when names are hidden")
  const internal = buildReportModel(dataset({ meta: { ...dataset().meta, exclude_internal: false } }), query, filters, opts)
  ok(internal.warnings.some((w) => w.includes("own team's accounts are included")) && internal.scope.find((s) => s.label === "Our own team's accounts")?.value === "Included", "warns when team accounts are included")
  const stale = buildReportModel(dataset({ health: { ...dataset().health, last_received_at: "2026-12-20T00:00:00Z" } }), query, filters, opts)
  ok(stale.dataNotes.stale !== null && stale.warnings.length === 1, "stale data is flagged")
}
{
  const odd = dataset({ modules: [{ ...baseModules[0], module_title: "सुरक्षा प्रशिक्षण" }, { ...baseModules[1], module_title: "Fire — safety “101” ✓" }, { ...baseModules[2], module_title: null }] })
  const m = buildReportModel(odd, query, filters, opts)
  ok(m.modules.rows.some((r) => r.name === "Module 1" || r.name.startsWith("Module")), "unreadable title falls back to Module n")
  ok(m.modules.rows.some((r) => r.name === "Fire — safety “101” ?"), "unsupported character becomes ?")
  ok(m.modules.rows.some((r) => r.name.startsWith("Module")), "missing title falls back")
}
{
  const many: ModuleRow[] = Array.from({ length: 40 }, (_, i) => ({ ...baseModules[0], processed_module_id: `k${i}`, module_title: `Module title number ${i}`, total_sessions: 100 - i, podcast: fmt({ sessions: 100 - i }), video: null }))
  const m = buildReportModel(dataset({ modules: many }), query, filters, opts)
  ok(m.modules.rows.length === LIMITS.modules && m.modules.total === 40 && m.modules.note?.includes("24 most played of 40"), "long lists are capped with a note")
  const all = buildReportModel(dataset({ modules: many }), query, filters, { ...opts, includeAllModules: true })
  ok(all.modules.rows.length === 40 && all.modules.note === null, "include-all lists every line")
}
{
  const empty = dataset({ modules: [], outcomes: [], languages: [], unconsumed: [], daily: [], peak_times: [], summary: { podcast: sum({ sessions: 0, learners: 0, total_seconds: 0, avg_seconds: null, completion_pct: null, avg_watched_pct: null, avg_progress_pct: null }), video: sum({ sessions: 0, learners: 0, total_seconds: 0, avg_seconds: null, completion_pct: null, avg_watched_pct: null, avg_progress_pct: null }), all: sum({ sessions: 0, learners: 0, total_seconds: 0, avg_seconds: null, completion_pct: null, avg_watched_pct: null, avg_progress_pct: null }) }, health: { last_received_at: null, per_day: [], by_surface: [], by_app_version: [] } })
  const m = buildReportModel(empty, query, filters, opts)
  ok(m.highlights.length === 1 && m.heat.total === 0 && m.modules.rows.length === 0, "an empty period still builds")
  const doc = buildReportPdf(m)
  ok(doc.getNumberOfPages() >= 1, "an empty period still draws a PDF")
}

// ---------- the report follows the data, not the current selection ----------
{
  const m = buildReportModel(dataset({ meta: { ...dataset().meta, surface: "mobile", language: "hinglish" } }), { ...DEFAULT_QUERY, surface: "web", language: "en", companyId: "all" }, filters, opts)
  ok(m.scope.find((s) => s.label === "Where it was played")?.value === "Mobile app only" && m.scope.find((s) => s.label === "Language")?.value === "Hindi (Hinglish)" && m.scope.find((s) => s.label === "Company")?.value === "Ernst & Young (demo)", "scope comes from what the server applied")
}

// ---------- the PDF ----------
{
  const m = buildReportModel(dataset(), query, filters, { ...opts, preparedFor: "Acme Ventures" })
  const doc = buildReportPdf(m)
  const pages = doc.getNumberOfPages()
  ok(pages >= 3 && pages <= 5, `standard report is short (${pages} pages)`)
  ok(reportFileName(m) === "content-insights-ernst-young-demo-30-nov-2026-to-29-dec-2026.pdf", `file name (${reportFileName(m)})`)
  const out = process.env.OUT_DIR
  if (out) {
    fs.mkdirSync(out, { recursive: true })
    fs.writeFileSync(`${out}/report-standard.pdf`, Buffer.from(doc.output("arraybuffer")))
    const many: ModuleRow[] = Array.from({ length: 60 }, (_, i) => ({ ...baseModules[i % 4], processed_module_id: `k${i}`, module_title: i === 3 ? "सुरक्षा प्रशिक्षण" : i === 5 ? "A very long module title that goes on and on to check that the table wraps it onto more lines instead of cutting it off" : `Module title number ${i}`, total_sessions: 200 - i }))
    const big = buildReportModel(dataset({ modules: many }, 90), { ...DEFAULT_QUERY }, filters, { ...opts, showModuleNames: true, includeAllModules: true })
    fs.writeFileSync(`${out}/report-long.pdf`, Buffer.from(buildReportPdf(big).output("arraybuffer")))
    const anon = buildReportModel(dataset({ meta: { ...dataset().meta, company_id: null } }), { ...DEFAULT_QUERY }, filters, { ...opts, showModuleNames: false })
    fs.writeFileSync(`${out}/report-anonymous.pdf`, Buffer.from(buildReportPdf(anon).output("arraybuffer")))
  }
}

console.log(`${checks - failures}/${checks} checks passed`)
if (failures) process.exit(1)
