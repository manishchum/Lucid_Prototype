"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount, formatPct } from "@/lib/insights-format"
import type { FormatGroup, OutcomeGroup, OutcomeRow } from "./types"

const PAGE = 15

const GROUPS: { key: FormatGroup; label: string; hint: string }[] = [
  { key: "podcast_only", label: "Podcast only", hint: "Used the podcast but not the video" },
  { key: "video_only", label: "Video only", hint: "Watched the video but not the podcast" },
  { key: "both", label: "Both", hint: "Used podcast and video" },
  { key: "neither", label: "Neither", hint: "Has module activity but no tracked podcast/video session" },
]

function GroupCell({ g }: { g: OutcomeGroup }) {
  if (g.learners === 0) return <TableCell className="border-l text-slate-300">–</TableCell>
  return (
    <TableCell className="border-l">
      <div className="text-sm tabular-nums text-slate-900">
        {formatCount(g.learners)} learner{g.learners === 1 ? "" : "s"}
      </div>
      <div className="text-xs tabular-nums text-slate-500">
        {g.quizzed === 0 ? "no quiz yet" : `${formatPct(g.pass_rate, 0)} pass · ${formatCount(g.quizzed)} quizzed`}
      </div>
      {g.avg_score_pct !== null && <div className="text-xs tabular-nums text-slate-500">avg score {formatPct(g.avg_score_pct, 0)}</div>}
    </TableCell>
  )
}

export function OutcomesSection({ outcomes }: { outcomes: OutcomeRow[] }) {
  const [includeInactive, setIncludeInactive] = useState(false)
  const [showAll, setShowAll] = useState(false)

  // Default: only modules that have tracked podcast/video sessions; "neither" rows alone are noise.
  const rows = useMemo(() => {
    const tracked = (o: OutcomeRow) =>
      o.groups.podcast_only.learners + o.groups.video_only.learners + o.groups.both.learners > 0
    const list = includeInactive ? outcomes : outcomes.filter(tracked)
    return [...list].sort((a, b) => {
      const ta = a.groups.podcast_only.learners + a.groups.video_only.learners + a.groups.both.learners
      const tb = b.groups.podcast_only.learners + b.groups.video_only.learners + b.groups.both.learners
      return tb - ta || (a.module_title ?? "").localeCompare(b.module_title ?? "")
    })
  }, [outcomes, includeInactive])

  const hidden = outcomes.length - outcomes.filter(
    (o) => o.groups.podcast_only.learners + o.groups.video_only.learners + o.groups.both.learners > 0,
  ).length
  const shown = showAll ? rows : rows.slice(0, PAGE)

  return (
    <section className="space-y-3" aria-labelledby="outcomes-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="outcomes-heading" className="text-lg font-semibold text-slate-900">Format and quiz outcome</h2>
          <p className="text-sm text-slate-500">
            For each module, learners grouped by which format they used, and how they did on the quiz (latest attempt).
          </p>
        </div>
        {hidden > 0 && (
          <div className="flex items-center gap-2">
            <Switch id="include-inactive" checked={includeInactive} onCheckedChange={setIncludeInactive} />
            <Label htmlFor="include-inactive" className="text-sm text-slate-600">
              Include {hidden} module{hidden === 1 ? "" : "s"} with no tracked sessions
            </Label>
          </div>
        )}
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {rows.length === 0 ? (
            <p className="p-6 text-sm text-slate-500">No modules with tracked sessions in this range.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-[220px]">Module</TableHead>
                  {GROUPS.map((g) => (
                    <TableHead key={g.key} className="border-l min-w-[150px]" title={g.hint}>{g.label}</TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((o) => (
                  <TableRow key={o.processed_module_id}>
                    <TableCell className="font-medium text-slate-900">{o.module_title || "Untitled module"}</TableCell>
                    {GROUPS.map((g) => <GroupCell key={g.key} g={o.groups[g.key]} />)}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      {rows.length > PAGE && (
        <Button variant="ghost" size="sm" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${rows.length} modules`}
        </Button>
      )}
    </section>
  )
}
