"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { Badge } from "@/components/ui/badge"
import { formatCount, formatPct } from "@/lib/insights-format"
import { OUTCOME_GROUP_HINTS } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import { Panel, TABLE_WRAP, TD, TH } from "./Panel"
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
  if (g.learners === 0) return <td className={`${TD} border-l border-slate-100 text-slate-300`}>–</td>
  return (
    <td className={`${TD} border-l border-slate-100`}>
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
    </td>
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
    <Panel id="outcomes-heading" title="Podcast, video and quiz results"
      description={'For each module: learners grouped by what they played before their latest quiz attempt, and how each group did on the quiz. A comparison, not proof: learners choose what to play, so this does not show that one type leads to better scores. Groups with fewer than 10 quiz-takers are marked "Small group". "Neither" means they opened the module but did not play a podcast or video.'}
      actions={
        <>
          {hidden > 0 && (
            <div className="flex items-center gap-2">
              <Switch id="include-inactive" checked={includeInactive} onCheckedChange={setIncludeInactive} />
              <Label htmlFor="include-inactive" className="text-[13px] text-slate-600">
                Also show {hidden} module{hidden === 1 ? "" : "s"} where nobody played a podcast or video
              </Label>
            </div>
          )}
          <CsvButton section="outcomes"
            headers={["Module", ...GROUPS.flatMap((g) => [`${g.label} learners`, `${g.label} quizzed`, `${g.label} passed`, `${g.label} pass rate %`, `${g.label} avg score %`])]}
            rows={rows.map((o) => [o.module_title || "Untitled module", ...GROUPS.flatMap((g) => { const x = o.groups[g.key]; return [x.learners, x.quizzed, x.passed, x.pass_rate, x.avg_score_pct] })])} />
        </>
      }>
      {rows.length === 0 ? (
        <p className="py-4 text-sm text-slate-500">No module had a podcast or video played in this time period.</p>
      ) : (
        <div className={TABLE_WRAP}>
          <table className="w-full">
            <thead>
              <tr>
                <th scope="col" className={`${TH} min-w-[200px]`}>Module</th>
                {GROUPS.map((g) => (
                  <th key={g.key} scope="col" className={`${TH} min-w-[150px] border-l border-slate-100`} title={g.hint}>{g.label}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.map((o) => (
                <tr key={o.processed_module_id} className="border-t border-slate-100">
                  <th scope="row" className={`${TD} text-left font-medium`}>{o.module_title || "Untitled module"}</th>
                  {GROUPS.map((g) => <GroupCell key={g.key} g={o.groups[g.key]} />)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > PAGE && (
        <Button variant="ghost" size="sm" className="mt-3" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${rows.length} modules`}
        </Button>
      )}
    </Panel>
  )
}
