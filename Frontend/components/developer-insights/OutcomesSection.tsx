"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Badge } from "@/components/ui/badge"
import { formatCount, formatPct } from "@/lib/insights-format"
import { OUTCOME_GROUP_HINTS } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import type { FormatGroup, OutcomeGroup, OutcomeRow } from "./types"

const PAGE = 15
export const LOW_SAMPLE = 10

const GROUPS: { key: FormatGroup; label: string; hint: string }[] = [
  { key: "podcast_only", label: "Podcast only", hint: OUTCOME_GROUP_HINTS.podcast_only },
  { key: "video_only", label: "Video only", hint: OUTCOME_GROUP_HINTS.video_only },
  { key: "both", label: "Podcast and video", hint: OUTCOME_GROUP_HINTS.both },
  { key: "neither", label: "Neither", hint: OUTCOME_GROUP_HINTS.neither },
]

function GroupCell({ g }: { g: OutcomeGroup }) {
  if (g.learners === 0) return <TableCell className="border-l text-slate-300">–</TableCell>
  return (
    <TableCell className="border-l">
      <div className="text-sm tabular-nums text-slate-900">
        {formatCount(g.learners)} learner{g.learners === 1 ? "" : "s"}
      </div>
      {g.quizzed === 0 ? (
        <div className="text-xs text-slate-500">no quiz taken yet</div>
      ) : (
        <div className="flex flex-wrap items-center gap-1.5 text-xs tabular-nums text-slate-500">
          <span className={g.quizzed < LOW_SAMPLE ? "text-slate-400" : ""}>{formatPct(g.pass_rate, 0)} passed</span>
          <span>of {formatCount(g.quizzed)} quiz-taker{g.quizzed === 1 ? "" : "s"}</span>
          {g.quizzed < LOW_SAMPLE && <Badge variant="outline" className="border-amber-300 px-1.5 py-0 text-[10px] text-amber-700">Small group</Badge>}
        </div>
      )}
      {g.avg_score_pct !== null && <div className="text-xs tabular-nums text-slate-500">average score {formatPct(g.avg_score_pct, 0)}</div>}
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
          <h2 id="outcomes-heading" className="text-lg font-semibold text-slate-900">Podcast, video and quiz results</h2>
          <p className="text-sm text-slate-500">
            For each module: learners grouped by what they played before their latest quiz attempt, and how each group did on the quiz.
          </p>
          <p className="text-sm text-slate-500">
            A comparison, not proof. Learners choose what to play, so this does not show that one type leads to better scores. Groups with fewer than 10 quiz-takers are marked &ldquo;Small group&rdquo;. &ldquo;Neither&rdquo; means they opened the module but did not play a podcast or video.
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <CsvButton section="outcomes"
            headers={["Module", ...GROUPS.flatMap((g) => [`${g.label} learners`, `${g.label} quizzed`, `${g.label} passed`, `${g.label} pass rate %`, `${g.label} avg score %`])]}
            rows={rows.map((o) => [o.module_title || "Untitled module", ...GROUPS.flatMap((g) => { const x = o.groups[g.key]; return [x.learners, x.quizzed, x.passed, x.pass_rate, x.avg_score_pct] })])} />
        {hidden > 0 && (
          <div className="flex items-center gap-2">
            <Switch id="include-inactive" checked={includeInactive} onCheckedChange={setIncludeInactive} />
            <Label htmlFor="include-inactive" className="text-sm text-slate-600">
              Also show {hidden} module{hidden === 1 ? "" : "s"} where nobody played a podcast or video
            </Label>
          </div>
        )}
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-0">
          {rows.length === 0 ? (
            <p className="p-6 text-sm text-slate-500">No module had a podcast or video played in this time period.</p>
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
