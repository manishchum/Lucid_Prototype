"use client"

import { useMemo, useState } from "react"
import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { shortDay } from "@/lib/insights-format"
import { PODCAST_LABEL, VIDEO_LABEL } from "@/lib/insights-terms"
import { FORMAT_COLORS, type DailyRow } from "./types"

type Metric = "sessions" | "learners"

/** Pivot daily rows (one per day and format) into one point per day. Exported for tests. */
export function pivotDaily(daily: DailyRow[], metric: Metric) {
  const m = new Map<string, { day: string; podcast: number; video: number }>()
  for (const r of daily) {
    const e = m.get(r.day) ?? { day: r.day, podcast: 0, video: 0 }
    e[r.content_type] += r[metric]
    m.set(r.day, e)
  }
  return [...m.values()].sort((a, b) => a.day.localeCompare(b.day))
}

export function TrendSection({ daily }: { daily: DailyRow[] }) {
  const [metric, setMetric] = useState<Metric>("sessions")
  const points = useMemo(() => pivotDaily(daily, metric), [daily, metric])

  return (
    <section className="space-y-3" aria-labelledby="trend-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="trend-heading" className="text-lg font-semibold text-slate-900">Plays over time</h2>
          <p className="text-sm text-slate-500">
            {metric === "sessions" ? "Number of plays" : "Number of learners"} each day, for the podcast and the explainer video. Days with no plays are not shown.
          </p>
        </div>
        <div className="flex gap-2" role="group" aria-label="Trend metric">
          {(["sessions", "learners"] as const).map((v) => (
            <Button key={v} size="sm" variant={metric === v ? "default" : "outline"} aria-pressed={metric === v} onClick={() => setMetric(v)}>
              {v === "sessions" ? "Plays" : "Learners"}
            </Button>
          ))}
        </div>
      </div>
      <Card className="border-slate-200">
        <CardContent className="h-72 p-4">
          {points.length === 0 ? (
            <p className="py-6 text-sm text-slate-500">Nothing was played in this time period.</p>
          ) : (
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={points} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="day" tickFormatter={shortDay} tickLine={false} minTickGap={24} />
                <YAxis allowDecimals={false} tickLine={false} />
                <Tooltip labelFormatter={(d) => shortDay(String(d))} />
                <Legend />
                <Area type="monotone" dataKey="podcast" name={PODCAST_LABEL} stroke={FORMAT_COLORS.podcast} fill={FORMAT_COLORS.podcast} fillOpacity={0.2} />
                <Area type="monotone" dataKey="video" name={VIDEO_LABEL} stroke={FORMAT_COLORS.video} fill={FORMAT_COLORS.video} fillOpacity={0.2} />
              </AreaChart>
            </ResponsiveContainer>
          )}
        </CardContent>
      </Card>
    </section>
  )
}
