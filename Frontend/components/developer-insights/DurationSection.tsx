"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { TERMS, typeLabel } from "@/lib/insights-terms"
import { Labelled } from "./InfoHint"
import { PctBar } from "./PctBar"
import { CsvButton } from "./CsvButton"
import { FORMAT_COLORS, type ContentFormat, type ModuleRow } from "./types"

interface Row {
  key: string
  title: string
  format: ContentFormat
  contentSeconds: number | null
  avgSeconds: number | null
  perLearner: number | null
  reach: number | null
  learners: number
  watchedPct: number | null // time actually played
  reachedPct: number | null // furthest point reached
  completion: number | null
  sessions: number
}

const PAGE = 15

export function DurationSection({ modules }: { modules: ModuleRow[] }) {
  const [order, setOrder] = useState<"worst" | "best">("worst")
  const [showAll, setShowAll] = useState(false)

  const rows = useMemo<Row[]>(() => {
    const out: Row[] = []
    for (const m of modules) {
      for (const f of ["podcast", "video"] as const) {
        const s = m[f]
        if (!s) continue
        out.push({
          key: `${m.processed_module_id}-${f}`,
          title: m.module_title || "Untitled module",
          format: f,
          contentSeconds: s.avg_content_seconds,
          avgSeconds: s.avg_seconds,
          perLearner: s.avg_seconds_per_learner,
          reach: s.reach_pct,
          learners: s.learners,
          watchedPct: s.avg_watched_pct,
          reachedPct: s.avg_progress_pct,
          completion: s.completion_pct,
          sessions: s.sessions,
        })
      }
    }
    out.sort((a, b) => {
      const d = (a.watchedPct ?? 101) - (b.watchedPct ?? 101)
      return order === "worst" ? d : -d
    })
    return out
  }, [modules, order])

  const shown = showAll ? rows : rows.slice(0, PAGE)

  return (
    <section className="space-y-3" aria-labelledby="duration-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="duration-heading" className="text-lg font-semibold text-slate-900">How much people finish</h2>
          <p className="text-sm text-slate-500">How long each podcast or video is, how much of it people really play, and how far they get. Rows are sorted by "Actually played". If "How far they got" is much higher than "Actually played", people are skipping ahead.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <CsvButton section="duration" headers={["Module", "Type", "Length (seconds)", "Average length of a play (seconds)", "Time per learner (seconds)", "Actually played (%)", "How far they got (%)", "Finished it (%)", "Tried it (%)", "Learners", "Plays"]}
            rows={rows.map((r) => [r.title, typeLabel(r.format), r.contentSeconds, r.avgSeconds, r.perLearner, r.watchedPct, r.reachedPct, r.completion, r.reach, r.learners, r.sessions])} />
          <Button size="sm" variant={order === "worst" ? "default" : "outline"} onClick={() => setOrder("worst")}>Lowest first</Button>
          <Button size="sm" variant={order === "best" ? "default" : "outline"} onClick={() => setOrder("best")}>Highest first</Button>
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {rows.length === 0 ? (
            <p className="p-6 text-sm text-slate-500">Nothing was played in this time period.</p>
          ) : (
            <div className="overflow-x-auto"><Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-[220px]">Module</TableHead>
                  <TableHead>Type</TableHead>
                  <TableHead><Labelled label={TERMS.length.label} hint={TERMS.length.hint} /></TableHead>
                  <TableHead><Labelled label="Average play" hint={TERMS.avgPlayLength.hint} /></TableHead>
                  <TableHead><Labelled label={TERMS.timePerLearner.label} hint={TERMS.timePerLearner.hint} /></TableHead>
                  <TableHead className="min-w-[180px]"><Labelled label={TERMS.actuallyPlayed.label} hint={TERMS.actuallyPlayed.hint} /></TableHead>
                  <TableHead className="min-w-[180px]"><Labelled label={TERMS.gotAsFar.label} hint={TERMS.gotAsFar.hint} /></TableHead>
                  <TableHead><Labelled label={TERMS.finished.label} hint={TERMS.finished.hint} /></TableHead>
                  <TableHead><Labelled label={TERMS.tried.label} hint={TERMS.tried.hint} /></TableHead>
                  <TableHead><Labelled label={TERMS.learners.label} hint={TERMS.learners.hint} /></TableHead>
                  <TableHead><Labelled label={TERMS.plays.label} hint={TERMS.plays.hint} /></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((r) => (
                  <TableRow key={r.key}>
                    <TableCell className="font-medium text-slate-900">{r.title}</TableCell>
                    <TableCell>
                      <span className="inline-flex items-center gap-1.5 text-sm">
                        <span className="h-2 w-2 rounded-full" style={{ background: FORMAT_COLORS[r.format] }} />
                        {typeLabel(r.format)}
                      </span>
                    </TableCell>
                    <TableCell className="tabular-nums">{formatDuration(r.contentSeconds)}</TableCell>
                    <TableCell className="tabular-nums">{formatDuration(r.avgSeconds)}</TableCell>
                    <TableCell className="tabular-nums">{formatDuration(r.perLearner)}</TableCell>
                    <TableCell>
                      <PctBar value={r.watchedPct} color={FORMAT_COLORS[r.format]} label="actually played" />
                    </TableCell>
                    <TableCell>
                      <PctBar value={r.reachedPct} color="#94a3b8" label="how far they got" />
                    </TableCell>
                    <TableCell className="tabular-nums">{formatPct(r.completion, 0)}</TableCell>
                    <TableCell className="tabular-nums">{formatPct(r.reach, 0)}</TableCell>
                    <TableCell className="tabular-nums">{formatCount(r.learners)}</TableCell>
                    <TableCell className="tabular-nums">{formatCount(r.sessions)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table></div>
          )}
        </CardContent>
      </Card>

      {rows.length > PAGE && (
        <Button variant="ghost" size="sm" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${rows.length} rows`}
        </Button>
      )}
    </section>
  )
}
