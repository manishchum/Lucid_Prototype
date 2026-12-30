"use client"

import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL, type Term } from "@/lib/insights-terms"
import { Labelled } from "./InfoHint"
import { Panel, TABLE_WRAP, TD, TH } from "./Panel"
import type { ContentInsights, SummaryStats } from "./types"

/** Total time / learners (the summary payload has no per-learner field). */
function perLearner(s: SummaryStats): number | null {
  return s.learners > 0 ? s.total_seconds / s.learners : null
}

interface Row {
  term: Term
  value: (s: SummaryStats) => string
  strong?: boolean
}

const ROWS: Row[] = [
  { term: TERMS.learners, value: (s) => formatCount(s.learners) },
  { term: TERMS.plays, value: (s) => formatCount(s.sessions) },
  { term: TERMS.totalTime, value: (s) => formatDuration(s.total_seconds) },
  { term: TERMS.avgPlayLength, value: (s) => formatDuration(s.avg_seconds) },
  { term: TERMS.timePerLearner, value: (s) => formatDuration(perLearner(s)) },
  { term: TERMS.finished, value: (s) => formatPct(s.completion_pct, 0), strong: true },
  { term: TERMS.actuallyPlayed, value: (s) => formatPct(s.avg_watched_pct, 0) },
  { term: TERMS.gotAsFar, value: (s) => formatPct(s.avg_progress_pct, 0) },
]

/** The comparison as plain rows (used by the page table and by the PDF report). */
export function compareRows(summary: ContentInsights["summary"]) {
  return ROWS.map((r) => ({
    label: r.term.label,
    hint: r.term.hint,
    podcast: r.value(summary.podcast),
    video: r.value(summary.video),
    both: r.value(summary.all),
    strong: !!r.strong,
  }))
}

/** Podcast, explainer video and both together, side by side. */
export function CompareTable({ data }: { data: ContentInsights }) {
  const { podcast, video, all } = data.summary
  return (
    <Panel id="compare-heading" title="Podcast vs explainer video"
      description="The main numbers side by side. Hover the (i) next to a label for a plain explanation.">
      <div className={TABLE_WRAP}>
        <table className="w-full">
          <thead>
            <tr>
              <th scope="col" className={`${TH} w-[34%]`}><span className="sr-only">Measure</span></th>
              <th scope="col" className={`${TH} text-indigo-700`}>{PODCAST_LABEL}</th>
              <th scope="col" className={`${TH} text-amber-700`}>{VIDEO_LABEL}</th>
              <th scope="col" className={TH}>Both together</th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((r) => (
              <tr key={r.term.label} className="border-t border-slate-100">
                <th scope="row" className={`${TD} text-left font-normal text-slate-700`}>
                  <Labelled label={r.term.label} hint={r.term.hint} />
                </th>
                <td className={`${TD} ${r.strong ? "font-semibold" : ""}`}>{r.value(podcast)}</td>
                <td className={`${TD} ${r.strong ? "font-semibold" : ""}`}>{r.value(video)}</td>
                <td className={`${TD} ${r.strong ? "font-semibold" : ""}`}>{r.value(all)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 text-xs text-slate-500">&ldquo;Both together&rdquo; counts a learner who used both only once.</p>
    </Panel>
  )
}
