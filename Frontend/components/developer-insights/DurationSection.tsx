"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { FORMAT_COLORS, type ContentFormat, type ModuleRow } from "./types"

interface Row {
  key: string
  title: string
  format: ContentFormat
  contentSeconds: number | null
  avgSeconds: number | null
  avgPct: number | null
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
          avgPct: s.avg_progress_pct,
          completion: s.completion_pct,
          sessions: s.sessions,
        })
      }
    }
    out.sort((a, b) => {
      const d = (a.avgPct ?? 101) - (b.avgPct ?? 101)
      return order === "worst" ? d : -d
    })
    return out
  }, [modules, order])

  const shown = showAll ? rows : rows.slice(0, PAGE)

  return (
    <section className="space-y-3" aria-labelledby="duration-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="duration-heading" className="text-lg font-semibold text-slate-900">Duration and drop-off</h2>
          <p className="text-sm text-slate-500">How long each item is, how much of it people actually consume, and where they leave.</p>
        </div>
        <div className="flex gap-2">
          <Button size="sm" variant={order === "worst" ? "default" : "outline"} onClick={() => setOrder("worst")}>Biggest drop-off first</Button>
          <Button size="sm" variant={order === "best" ? "default" : "outline"} onClick={() => setOrder("best")}>Most watched first</Button>
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {rows.length === 0 ? (
            <p className="p-6 text-sm text-slate-500">No sessions in this range.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-[220px]">Module</TableHead>
                  <TableHead>Format</TableHead>
                  <TableHead>Length</TableHead>
                  <TableHead>Avg time per session</TableHead>
                  <TableHead className="min-w-[180px]">Avg % consumed</TableHead>
                  <TableHead>Completed</TableHead>
                  <TableHead>Sessions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((r) => (
                  <TableRow key={r.key}>
                    <TableCell className="font-medium text-slate-900">{r.title}</TableCell>
                    <TableCell>
                      <span className="inline-flex items-center gap-1.5 text-sm">
                        <span className="h-2 w-2 rounded-full" style={{ background: FORMAT_COLORS[r.format] }} />
                        {r.format === "podcast" ? "Podcast" : "Video"}
                      </span>
                    </TableCell>
                    <TableCell className="tabular-nums">{formatDuration(r.contentSeconds)}</TableCell>
                    <TableCell className="tabular-nums">{formatDuration(r.avgSeconds)}</TableCell>
                    <TableCell>
                      <div className="flex items-center gap-2">
                        <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-100" role="img"
                          aria-label={`Average ${formatPct(r.avgPct, 0)} consumed`}>
                          <div className="h-full rounded-full" style={{ width: `${Math.min(100, Math.max(0, r.avgPct ?? 0))}%`, background: FORMAT_COLORS[r.format] }} />
                        </div>
                        <span className="tabular-nums text-sm">{formatPct(r.avgPct, 0)}</span>
                      </div>
                    </TableCell>
                    <TableCell className="tabular-nums">{formatPct(r.completion, 0)}</TableCell>
                    <TableCell className="tabular-nums">{formatCount(r.sessions)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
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
