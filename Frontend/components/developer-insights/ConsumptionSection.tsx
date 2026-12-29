"use client"

import { useMemo, useState } from "react"
import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { TERMS, VIDEO_LABEL } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import { InfoHint } from "./InfoHint"
import type { ContentFormat, FormatStats, ModuleRow } from "./types"

type SortKey =
  | "total_sessions"
  | "podcast_learners"
  | "podcast_seconds"
  | "podcast_completion"
  | "podcast_reach"
  | "video_learners"
  | "video_seconds"
  | "video_completion"
  | "video_reach"

const PAGE = 15

const FMT_FIELDS = ["Learners", "Plays", "Total time (seconds)", "Time per learner (seconds)", "Actually played (%)", "How far they got (%)", "Finished it (%)", "Tried it (%)"]
const csvHeaders = [
  "Module", "Opened by", "Total plays",
  ...FMT_FIELDS.map((f) => `Podcast ${f}`),
  ...FMT_FIELDS.map((f) => `Explainer video ${f}`),
]
const fmtCells = (s: FormatStats | null): unknown[] =>
  s ? [s.learners, s.sessions, s.total_seconds, s.avg_seconds_per_learner, s.avg_watched_pct, s.avg_progress_pct, s.completion_pct, s.reach_pct]
    : FMT_FIELDS.map(() => "")
const csvRow = (m: ModuleRow): unknown[] => [m.module_title || "Untitled module", m.openers, m.total_sessions, ...fmtCells(m.podcast), ...fmtCells(m.video)]

function pick(row: ModuleRow, key: SortKey): number {
  const fmt = (f: ContentFormat): FormatStats | null => row[f]
  switch (key) {
    case "total_sessions": return row.total_sessions
    case "podcast_learners": return fmt("podcast")?.learners ?? -1
    case "podcast_seconds": return fmt("podcast")?.total_seconds ?? -1
    case "podcast_completion": return fmt("podcast")?.completion_pct ?? -1
    case "podcast_reach": return fmt("podcast")?.reach_pct ?? -1
    case "video_reach": return fmt("video")?.reach_pct ?? -1
    case "video_learners": return fmt("video")?.learners ?? -1
    case "video_seconds": return fmt("video")?.total_seconds ?? -1
    case "video_completion": return fmt("video")?.completion_pct ?? -1
  }
}

function SortHead({
  label, k, sortKey, dir, onSort, className, hint,
}: { label: string; k: SortKey; sortKey: SortKey; dir: "asc" | "desc"; onSort: (k: SortKey) => void; className?: string; hint?: string }) {
  const active = sortKey === k
  return (
    <TableHead className={className} aria-sort={active ? (dir === "asc" ? "ascending" : "descending") : "none"}>
      <span className="inline-flex items-center gap-1">
        <button type="button" onClick={() => onSort(k)} className="inline-flex items-center gap-1 font-medium hover:text-slate-900">
          {label}
          {active ? (dir === "asc" ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />) : <ArrowUpDown className="h-3 w-3 opacity-40" />}
        </button>
        {hint ? <InfoHint text={hint} /> : null}
      </span>
    </TableHead>
  )
}

function FormatCells({ s }: { s: FormatStats | null }) {
  if (!s) {
    return (
      <>
        {/* one cell per column of the block: Learners, Time, Finished it, Tried it */}
        <TableCell className="text-slate-300">–</TableCell>
        <TableCell className="text-slate-300">–</TableCell>
        <TableCell className="text-slate-300">–</TableCell>
        <TableCell className="text-slate-300">–</TableCell>
      </>
    )
  }
  return (
    <>
      <TableCell className="tabular-nums">{formatCount(s.learners)}</TableCell>
      <TableCell className="tabular-nums">{formatDuration(s.total_seconds)}</TableCell>
      <TableCell className="tabular-nums">{formatPct(s.completion_pct, 0)}</TableCell>
      <TableCell className="tabular-nums">{formatPct(s.reach_pct, 0)}</TableCell>
    </>
  )
}

export function ConsumptionSection({ modules, onSelectModule }: { modules: ModuleRow[]; onSelectModule?: (m: ModuleRow) => void }) {
  const [sortKey, setSortKey] = useState<SortKey>("total_sessions")
  const [dir, setDir] = useState<"asc" | "desc">("desc")
  const [showAll, setShowAll] = useState(false)

  const sorted = useMemo(() => {
    const m = [...modules]
    m.sort((a, b) => {
      const d = pick(a, sortKey) - pick(b, sortKey)
      if (d !== 0) return dir === "asc" ? d : -d
      return (a.module_title ?? "").localeCompare(b.module_title ?? "")
    })
    return m
  }, [modules, sortKey, dir])

  const onSort = (k: SortKey) => {
    if (k === sortKey) setDir((d) => (d === "asc" ? "desc" : "asc"))
    else { setSortKey(k); setDir("desc") }
  }

  const rows = showAll ? sorted : sorted.slice(0, PAGE)

  return (
    <section className="space-y-3" aria-labelledby="consumption-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="consumption-heading" className="text-lg font-semibold text-slate-900">Most and least played</h2>
          <p className="text-sm text-slate-500">Modules that were played at least once in this time period. Click a column heading to sort, or a module name to see it in detail.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <CsvButton section="modules" headers={csvHeaders} rows={sorted.map(csvRow)} />
          <Button size="sm" variant={sortKey === "total_sessions" && dir === "desc" ? "default" : "outline"}
            onClick={() => { setSortKey("total_sessions"); setDir("desc") }}>Most played</Button>
          <Button size="sm" variant={sortKey === "total_sessions" && dir === "asc" ? "default" : "outline"}
            onClick={() => { setSortKey("total_sessions"); setDir("asc") }}>Least played</Button>
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {modules.length === 0 ? (
            <p className="p-6 text-sm text-slate-500">Nothing was played in this time period.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead rowSpan={2} className="min-w-[220px]">Module</TableHead>
                  <SortHead label="Plays" k="total_sessions" sortKey={sortKey} dir={dir} onSort={onSort} className="text-slate-900" hint={TERMS.plays.hint} />
                  <TableHead colSpan={4} className="border-l text-center text-indigo-600">Podcast</TableHead>
                  <TableHead colSpan={4} className="border-l text-center text-amber-600">{VIDEO_LABEL}</TableHead>
                </TableRow>
                <TableRow>
                  <TableHead className="text-xs text-slate-400">podcast + video together</TableHead>
                  <SortHead label="Learners" k="podcast_learners" sortKey={sortKey} dir={dir} onSort={onSort} className="border-l" />
                  <SortHead label="Time" k="podcast_seconds" sortKey={sortKey} dir={dir} onSort={onSort} hint={TERMS.totalTime.hint} />
                  <SortHead label="Finished it" k="podcast_completion" sortKey={sortKey} dir={dir} onSort={onSort} hint={TERMS.finished.hint} />
                  <SortHead label="Tried it" k="podcast_reach" sortKey={sortKey} dir={dir} onSort={onSort} hint={TERMS.tried.hint} />
                  <SortHead label="Learners" k="video_learners" sortKey={sortKey} dir={dir} onSort={onSort} className="border-l" />
                  <SortHead label="Time" k="video_seconds" sortKey={sortKey} dir={dir} onSort={onSort} hint={TERMS.totalTime.hint} />
                  <SortHead label="Finished it" k="video_completion" sortKey={sortKey} dir={dir} onSort={onSort} hint={TERMS.finished.hint} />
                  <SortHead label="Tried it" k="video_reach" sortKey={sortKey} dir={dir} onSort={onSort} hint={TERMS.tried.hint} />
                </TableRow>
              </TableHeader>
              <TableBody>
                {rows.map((m) => (
                  <TableRow key={m.processed_module_id}>
                    <TableCell className="font-medium text-slate-900">
                      {onSelectModule ? (
                        <button type="button" onClick={() => onSelectModule(m)}
                          className="text-left underline-offset-2 hover:text-indigo-600 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-500">
                          {m.module_title || "Untitled module"}
                        </button>
                      ) : (m.module_title || "Untitled module")}
                    </TableCell>
                    <TableCell className="tabular-nums">{formatCount(m.total_sessions)}</TableCell>
                    <FormatCells s={m.podcast} />
                    <FormatCells s={m.video} />
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {sorted.length > PAGE && (
        <Button variant="ghost" size="sm" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${sorted.length} modules`}
        </Button>
      )}
    </section>
  )
}
