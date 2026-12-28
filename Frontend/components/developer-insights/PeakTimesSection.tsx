"use client"

import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { DAY_LABELS, heatIntensity, hourLabel } from "@/lib/insights-format"
import type { PeakCell } from "./types"

type View = "both" | "podcast" | "video"

const COLORS: Record<View, [number, number, number]> = {
  both: [15, 118, 110], // teal
  podcast: [99, 102, 241], // indigo
  video: [245, 158, 11], // amber
}

export function PeakTimesSection({ cells }: { cells: PeakCell[] }) {
  const [view, setView] = useState<View>("both")

  const { grid, max, busiest, total } = useMemo(() => {
    const g: { sessions: number; learners: number }[][] = Array.from({ length: 7 }, () =>
      Array.from({ length: 24 }, () => ({ sessions: 0, learners: 0 })),
    )
    let sum = 0
    for (const c of cells) {
      if (view !== "both" && c.content_type !== view) continue
      if (c.dow < 1 || c.dow > 7 || c.hour < 0 || c.hour > 23) continue
      const slot = g[c.dow - 1][c.hour]
      slot.sessions += c.sessions
      slot.learners += c.learners // exact only for a single format; hidden for "both"
      sum += c.sessions
    }
    let m = 0
    let best: { d: number; h: number; s: number } | null = null
    g.forEach((row, d) => row.forEach((slot, h) => {
      if (slot.sessions > m) { m = slot.sessions; best = { d, h, s: slot.sessions } }
    }))
    return { grid: g, max: m, busiest: best as { d: number; h: number; s: number } | null, total: sum }
  }, [cells, view])

  const [r, g, b] = COLORS[view]

  return (
    <section className="space-y-3" aria-labelledby="peak-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="peak-heading" className="text-lg font-semibold text-slate-900">Peak times</h2>
          <p className="text-sm text-slate-500">When sessions start, by day and hour. All times are IST (India Standard Time).</p>
        </div>
        <div className="flex gap-2" role="group" aria-label="Format">
          {(["both", "podcast", "video"] as const).map((v) => (
            <Button key={v} size="sm" variant={view === v ? "default" : "outline"} onClick={() => setView(v)}>
              {v === "both" ? "Both" : v === "podcast" ? "Podcast" : "Video"}
            </Button>
          ))}
        </div>
      </div>

      <Card className="border-slate-200">
        <CardContent className="p-4">
          {total === 0 ? (
            <p className="py-6 text-sm text-slate-500">No sessions in this range.</p>
          ) : (
            <>
              {busiest && (
                <p className="mb-3 text-sm text-slate-600">
                  Busiest slot: <span className="font-medium text-slate-900">{DAY_LABELS[busiest.d]} {hourLabel(busiest.h)}</span>{" "}
                  with {busiest.s} session{busiest.s === 1 ? "" : "s"}.
                </p>
              )}
              <div className="overflow-x-auto">
                <div className="min-w-[640px]">
                  <div className="grid gap-[2px]" style={{ gridTemplateColumns: "44px repeat(24, minmax(0, 1fr))" }}>
                    <div />
                    {Array.from({ length: 24 }, (_, h) => (
                      <div key={h} className="text-center text-[10px] text-slate-400">{h % 3 === 0 ? String(h).padStart(2, "0") : ""}</div>
                    ))}
                    {grid.map((row, d) => (
                      <div key={d} className="contents">
                        <div className="pr-2 text-right text-xs leading-6 text-slate-500">{DAY_LABELS[d]}</div>
                        {row.map((slot, h) => {
                          const a = heatIntensity(slot.sessions, max)
                          const label = `${DAY_LABELS[d]} ${hourLabel(h)} IST: ${slot.sessions} session${slot.sessions === 1 ? "" : "s"}` +
                            (view !== "both" && slot.sessions > 0 ? `, ${slot.learners} learner${slot.learners === 1 ? "" : "s"}` : "")
                          return (
                            <div
                              key={h}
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
            </>
          )}
        </CardContent>
      </Card>
    </section>
  )
}
