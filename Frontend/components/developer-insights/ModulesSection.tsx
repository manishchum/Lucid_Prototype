"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { TERMS, typeLabel } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import { Labelled } from "./InfoHint"
import { PctBar } from "./PctBar"
import { Panel, Pills, TABLE_WRAP, TD, TH } from "./Panel"
import { FORMAT_COLORS, type ContentFormat, type ModuleRow } from "./types"

export type ModuleSort = "most" | "least" | "skipped"

export interface ModuleLine {
  key: string
  module: ModuleRow
  title: string
  format: ContentFormat
  length: number | null
  plays: number
  learners: number
  finished: number | null
  played: number | null // time actually played
  reached: number | null // furthest point reached
  tried: number | null
  avgPlay: number | null
  perLearner: number | null
  /** How much further people get than they really play (a sign of skipping ahead). */
  gap: number
}

/** One line per module and type (podcast / explainer video). Exported for tests. */
export function buildLines(modules: ModuleRow[]): ModuleLine[] {
  const out: ModuleLine[] = []
  for (const m of modules) {
    for (const f of ["podcast", "video"] as const) {
      const s = m[f]
      if (!s) continue
      out.push({
        key: `${m.processed_module_id}-${f}`,
        module: m,
        title: m.module_title || "Untitled module",
        format: f,
        length: s.avg_content_seconds,
        plays: s.sessions,
        learners: s.learners,
        finished: s.completion_pct,
        played: s.avg_watched_pct,
        reached: s.avg_progress_pct,
        tried: s.reach_pct,
        avgPlay: s.avg_seconds,
        perLearner: s.avg_seconds_per_learner,
        gap: (s.avg_progress_pct ?? 0) - (s.avg_watched_pct ?? 0),
      })
    }
  }
  return out
}

export function sortLines(lines: ModuleLine[], sort: ModuleSort): ModuleLine[] {
  const by = (f: (l: ModuleLine) => number, dir: 1 | -1) => (a: ModuleLine, b: ModuleLine) =>
    dir * (f(a) - f(b)) || a.title.localeCompare(b.title)
  const copy = [...lines]
  if (sort === "least") return copy.sort(by((l) => l.plays, 1))
  if (sort === "skipped") return copy.sort(by((l) => l.gap, -1))
  return copy.sort(by((l) => l.plays, -1))
}

const PAGE = 15

export function ModulesSection({ modules, onSelectModule }: { modules: ModuleRow[]; onSelectModule?: (m: ModuleRow) => void }) {
  const [sort, setSort] = useState<ModuleSort>("most")
  const [showAll, setShowAll] = useState(false)

  const lines = useMemo(() => sortLines(buildLines(modules), sort), [modules, sort])
  const shown = showAll ? lines : lines.slice(0, PAGE)

  return (
    <Panel id="modules-heading" title="Modules"
      description="Every module that was played in this time period, one line for the podcast and one for the explainer video. Click a module name to see it in detail."
      actions={
        <>
          <CsvButton section="modules"
            headers={["Module", "Type", "Length (seconds)", "Plays", "Learners", "Total time (seconds)", "Average length of a play (seconds)", "Time per learner (seconds)", "Finished it (%)", "Actually played (%)", "How far they got (%)", "Tried it (%)"]}
            rows={lines.map((l) => {
              const s = l.module[l.format]
              return [l.title, typeLabel(l.format), l.length, l.plays, l.learners, s?.total_seconds ?? "", l.avgPlay, l.perLearner, l.finished, l.played, l.reached, l.tried]
            })} />
          <Pills label="Sort" value={sort} onChange={setSort}
            options={[["most", "Most played"], ["least", "Least played"], ["skipped", "Most skipped ahead"]]} />
        </>
      }>
      {lines.length === 0 ? (
        <p className="py-4 text-sm text-slate-500">Nothing was played in this time period.</p>
      ) : (
        <div className={TABLE_WRAP}>
          <table className="w-full">
            <thead>
              <tr>
                <th scope="col" className={`${TH} min-w-[200px]`}>Module</th>
                <th scope="col" className={TH}>Type</th>
                <th scope="col" className={TH}><Labelled label={TERMS.length.label} hint={TERMS.length.hint} /></th>
                <th scope="col" className={TH}><Labelled label={TERMS.plays.label} hint={TERMS.plays.hint} /></th>
                <th scope="col" className={TH}><Labelled label={TERMS.learners.label} hint={TERMS.learners.hint} /></th>
                <th scope="col" className={TH}><Labelled label={TERMS.finished.label} hint={TERMS.finished.hint} /></th>
                <th scope="col" className={`${TH} min-w-[150px]`}><Labelled label={TERMS.actuallyPlayed.label} hint={TERMS.actuallyPlayed.hint} /></th>
                <th scope="col" className={`${TH} min-w-[150px]`}><Labelled label={TERMS.gotAsFar.label} hint={TERMS.gotAsFar.hint} /></th>
                <th scope="col" className={TH}><Labelled label={TERMS.tried.label} hint={TERMS.tried.hint} /></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((l) => (
                <tr key={l.key} className="border-t border-slate-100">
                  <th scope="row" className={`${TD} text-left font-medium`}>
                    {onSelectModule ? (
                      <button type="button" onClick={() => onSelectModule(l.module)}
                        className="text-left underline-offset-2 hover:text-indigo-600 hover:underline focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-500">
                        {l.title}
                      </button>
                    ) : l.title}
                  </th>
                  <td className={TD}>
                    <span className="inline-flex items-center gap-1.5">
                      <span className="h-2 w-2 rounded-full" style={{ background: FORMAT_COLORS[l.format] }} />
                      {typeLabel(l.format)}
                    </span>
                  </td>
                  <td className={TD}>{formatDuration(l.length)}</td>
                  <td className={TD}>{formatCount(l.plays)}</td>
                  <td className={TD}>{formatCount(l.learners)}</td>
                  <td className={TD}>{formatPct(l.finished, 0)}</td>
                  <td className={TD}><PctBar value={l.played} color={FORMAT_COLORS[l.format]} label="actually played" /></td>
                  <td className={TD}><PctBar value={l.reached} color="#94a3b8" label="how far they got" /></td>
                  <td className={TD}>{formatPct(l.tried, 0)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {lines.length > PAGE && (
        <Button variant="ghost" size="sm" className="mt-3" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${lines.length} lines`}
        </Button>
      )}
    </Panel>
  )
}
