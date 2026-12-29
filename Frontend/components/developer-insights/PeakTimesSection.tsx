"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { DAY_LABELS, heatIntensity, hourLabel, perDayAvg } from "@/lib/insights-format"
import { PODCAST_LABEL, VIDEO_LABEL, typeLabel } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import type { PeakCell } from "./types"

type View = "both" | "podcast" | "video"
export type PeakMetric = "sessions" | "minutes"
export type PeakScale = "total" | "avg"

const COLORS: Record<View, [number, number, number]> = {
  both: [15, 118, 110], // teal
  podcast: [99, 102, 241], // indigo
  video: [245, 158, 11], // amber
}

export interface PeakGrid {
  values: number[][] // [dow-1][hour], in the chosen metric and scale
  max: number
  busiest: { d: number; h: number; v: number } | null
  total: number
}

/** Build the 7x24 grid for the chosen format, metric and scale. Exported for tests. */
export function buildPeakGrid(
  cells: PeakCell[],
  view: View,
  metric: PeakMetric,
  scale: PeakScale,
  weekdayCounts: Record<string, number>,
): PeakGrid {
  const raw: number[][] = Array.from({ length: 7 }, () => Array.from({ length: 24 }, () => 0))
  let total = 0
  for (const c of cells) {
    if (view !== "both" && c.content_type !== view) continue
    if (c.dow < 1 || c.dow > 7 || c.hour < 0 || c.hour > 23) continue
    const v = metric === "sessions" ? c.sessions : (c.watched_seconds ?? 0) / 60
    raw[c.dow - 1][c.hour] += v
    total += v
  }
  const values = raw.map((row, d) => row.map((v) => (scale === "avg" ? perDayAvg(v, d + 1, weekdayCounts) : v)))
  let max = 0
  let busiest: PeakGrid["busiest"] = null
  values.forEach((row, d) => row.forEach((v, h) => {
    if (v > max) { max = v; busiest = { d, h, v } }
  }))
  return { values, max, busiest, total }
}

function fmtVal(v: number, metric: PeakMetric, scale: PeakScale): string {
  const unit = metric === "sessions" ? ["play", "plays"] : ["minute", "minutes"]
  const n = metric === "sessions" && scale === "total" ? String(Math.round(v)) : v >= 10 ? String(Math.round(v)) : v.toFixed(1)
  const label = Number(n) === 1 ? unit[0] : unit[1]
  return `${n} ${label}${scale === "avg" ? " per day" : ""}`
}

function Toggle<T extends string>({
  label, value, options, onChange,
}: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="flex items-center gap-1.5" role="group" aria-label={label}>
      <span className="mr-0.5 text-xs text-slate-500" aria-hidden="true">{label}:</span>
      {options.map(([v, text]) => (
        <Button key={v} size="sm" variant={value === v ? "default" : "outline"} aria-pressed={value === v} onClick={() => onChange(v)}>
          {text}
        </Button>
      ))}
    </div>
  )
}

export function PeakTimesSection({
  cells, weekdayCounts, timezone, timezoneLabel,
}: { cells: PeakCell[]; weekdayCounts: Record<string, number>; timezone: string; timezoneLabel?: string }) {
  const [view, setView] = useState<View>("both")
  const [metric, setMetric] = useState<PeakMetric>("sessions")
  const [scale, setScale] = useState<PeakScale>("total")

  const { values, max, busiest, total } = useMemo(
    () => buildPeakGrid(cells, view, metric, scale, weekdayCounts),
    [cells, view, metric, scale, weekdayCounts],
  )
  const [r, g, b] = COLORS[view]
  const tzName = timezoneLabel || timezone

  return (
    <section className="space-y-3" aria-labelledby="peak-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="peak-heading" className="text-lg font-semibold text-slate-900">When people listen and watch</h2>
          <p className="text-sm text-slate-500">Each square is an hour of a weekday and shows when plays started, in {tzName}. Darker means busier. Hover a square to see its number.</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <CsvButton section="peak-times" headers={["Weekday", "Hour", "Type", "Plays", "Learners", "Minutes played"]}
            rows={cells.map((c) => [DAY_LABELS[c.dow - 1] ?? c.dow, hourLabel(c.hour), typeLabel(c.content_type), c.sessions, c.learners, Math.round(((c.watched_seconds ?? 0) / 60) * 10) / 10])} />
          <Toggle label="Show" value={view} onChange={setView}
            options={[["both", "Both"], ["podcast", PODCAST_LABEL], ["video", VIDEO_LABEL]]} />
          <Toggle label="Count by" value={metric} onChange={setMetric}
            options={[["sessions", "Plays"], ["minutes", "Minutes played"]]} />
          <Toggle label="Totals" value={scale} onChange={setScale}
            options={[["total", "Total"], ["avg", "Average per day"]]} />
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-4">
          {total === 0 ? (
            <p className="py-6 text-sm text-slate-500">Nothing was played in this time period.</p>
          ) : (
            <>
              {busiest && (
                <p className="mb-3 text-sm text-slate-600">
                  Busiest time: <span className="font-medium text-slate-900">{DAY_LABELS[busiest.d]} {hourLabel(busiest.h)}</span>{" "}
                  with {fmtVal(busiest.v, metric, scale)}.
                </p>
              )}
              <div className="overflow-x-auto">
                <div className="min-w-[640px]" role="group" aria-label={`When people listen and watch, by weekday and hour, ${tzName}`}>
                  <div className="grid gap-[2px]" style={{ gridTemplateColumns: "44px repeat(24, minmax(0, 1fr))" }}>
                    <div />
                    {Array.from({ length: 24 }, (_, h) => (
                      <div key={h} aria-hidden="true" className="text-center text-[10px] text-slate-400">{h % 3 === 0 ? String(h).padStart(2, "0") : ""}</div>
                    ))}
                    {values.map((row, d) => (
                      <div key={d} className="contents">
                        <div className="pr-2 text-right text-xs leading-6 text-slate-500">{DAY_LABELS[d]}</div>
                        {row.map((v, h) => {
                          const a = heatIntensity(v, max)
                          const label = `${DAY_LABELS[d]} ${hourLabel(h)}, ${fmtVal(v, metric, scale)}`
                          return (
                            <div
                              key={h}
                              role="img"
                              title={label}
                              aria-label={label}
                              className="h-6 rounded-[3px] border border-slate-100"
                              style={{ background: a === 0 ? "#f8fafc" : `rgba(${r}, ${g}, ${b}, ${0.15 + a * 0.85})` }}
                            />
                          )
                        })}
                      </div>
                    ))}
                  </div>
                  <div className="mt-3 flex items-center justify-end gap-2 text-xs text-slate-500">
                    Fewer
                    {[0.15, 0.4, 0.65, 1].map((a) => (
                      <span key={a} className="h-3 w-5 rounded-[3px]" style={{ background: `rgba(${r}, ${g}, ${b}, ${a})` }} />
                    ))}
                    More
                  </div>
                </div>
              </div>

              {/* Screen-reader data table: colour is not the only way to read the heatmap. */}
              <table className="sr-only">
                <caption>When people listen and watch, by weekday and hour in {tzName}: {metric === "sessions" ? "plays" : "minutes played"}, {scale === "avg" ? "average per day" : "total"}</caption>
                <thead>
                  <tr>
                    <th scope="col">Weekday</th>
                    {Array.from({ length: 24 }, (_, h) => <th key={h} scope="col">{hourLabel(h)}</th>)}
                  </tr>
                </thead>
                <tbody>
                  {values.map((row, d) => (
                    <tr key={d}>
                      <th scope="row">{DAY_LABELS[d]}</th>
                      {row.map((v, h) => <td key={h}>{scale === "total" && metric === "sessions" ? Math.round(v) : v.toFixed(1)}</td>)}
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </CardContent>
      </Card>
    </section>
  )
}
