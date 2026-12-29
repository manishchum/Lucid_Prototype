"use client"

import { useMemo } from "react"
import { formatCount, formatPct, languageLabel } from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL, typeLabel } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import { Panel } from "./Panel"
import type { LanguageRow } from "./types"

interface Group {
  language: string
  plays: number
  podcast?: LanguageRow
  video?: LanguageRow
}

/** One entry per language with its two types, busiest first. Exported for tests. */
export function groupLanguages(rows: LanguageRow[]): Group[] {
  const m = new Map<string, Group>()
  for (const r of rows) {
    const g = m.get(r.language) ?? { language: r.language, plays: 0 }
    g.plays += r.sessions
    g[r.content_type] = r
    m.set(r.language, g)
  }
  return [...m.values()].sort((a, b) => b.plays - a.plays || a.language.localeCompare(b.language))
}

function Part({ label, row }: { label: string; row?: LanguageRow }) {
  if (!row) return null
  return (
    <span>
      {label}: {formatCount(row.sessions)} {row.sessions === 1 ? "play" : "plays"}, {formatPct(row.avg_watched_pct, 0)} actually played
    </span>
  )
}

export function LanguageSection({ rows }: { rows: LanguageRow[] }) {
  const groups = useMemo(() => groupLanguages(rows), [rows])
  const total = groups.reduce((n, g) => n + g.plays, 0)

  return (
    <Panel id="language-heading" title="Languages" description="Which languages people play podcasts and videos in."
      actions={<CsvButton section="language" headers={["Language", "Type", "Learners", "Plays", "Total time (seconds)", "Actually played (%)"]}
        rows={rows.map((r) => [languageLabel(r.language), typeLabel(r.content_type), r.learners, r.sessions, r.total_seconds, r.avg_watched_pct])} />}>
      {groups.length === 0 ? (
        <p className="py-4 text-sm text-slate-500">Nothing was played in this time period.</p>
      ) : (
        <ul className="divide-y divide-slate-100" aria-label="Plays by language">
          {groups.map((g) => {
            const share = total > 0 ? (g.plays / total) * 100 : 0
            return (
              <li key={g.language} className="space-y-1.5 py-3 first:pt-0 last:pb-0">
                <div className="flex items-center gap-3 text-[13px]">
                  <span className="w-32 shrink-0 font-medium text-slate-900">{languageLabel(g.language)}</span>
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100" role="img"
                    aria-label={`${share.toFixed(0)}% of all plays`}>
                    <div className="h-full rounded-full bg-indigo-600" style={{ width: `${share}%` }} />
                  </div>
                  <span className="w-24 shrink-0 text-right tabular-nums text-slate-700">{formatCount(g.plays)} {g.plays === 1 ? "play" : "plays"}</span>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-0.5 pl-[8.75rem] text-xs text-slate-500">
                  <Part label={PODCAST_LABEL} row={g.podcast} />
                  <Part label={VIDEO_LABEL} row={g.video} />
                </div>
              </li>
            )
          })}
        </ul>
      )}
      <p className="mt-3 text-xs text-slate-500">&ldquo;{TERMS.actuallyPlayed.label}&rdquo; is how much of it people really played, on average.</p>
    </Panel>
  )
}
