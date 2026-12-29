"use client"

import { useMemo, useState } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { shortDay } from "@/lib/insights-format"
import { PODCAST_LABEL, VIDEO_LABEL } from "@/lib/insights-terms"
import { Panel, Pills } from "./Panel"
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
  const stacked = metric === "sessions" // learners are counted per format, so they sit side by side

  return (
    <Panel id="trend-heading" title="Plays over time"
      description={`${metric === "sessions" ? "Number of plays" : "Number of learners"} each day. Days with no plays are not shown.`}
      actions={<Pills label="Show" value={metric} onChange={setMetric} options={[["sessions", "Plays"], ["learners", "Learners"]]} />}>
      <div className="h-80" role="img" aria-label={`${metric === "sessions" ? "Plays" : "Learners"} per day, podcast and explainer video`}>
        {points.length === 0 ? (
          <p className="py-6 text-sm text-slate-500">Nothing was played in this time period.</p>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={points} margin={{ top: 8, right: 8, left: -12, bottom: 0 }} barCategoryGap="22%">
              <CartesianGrid strokeDasharray="3 3" vertical={false} stroke="#e5e7eb" />
              <XAxis dataKey="day" tickFormatter={shortDay} tickLine={false} axisLine={false} minTickGap={24} tick={{ fontSize: 12, fill: "#5b6472" }} />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} tick={{ fontSize: 12, fill: "#5b6472" }} />
              <Tooltip labelFormatter={(d) => shortDay(String(d))} cursor={{ fill: "#f1f5f9" }} />
              <Legend iconType="square" wrapperStyle={{ fontSize: 12 }} />
              <Bar dataKey="podcast" name={PODCAST_LABEL} stackId={stacked ? "a" : undefined} fill={FORMAT_COLORS.podcast} radius={stacked ? 0 : [3, 3, 0, 0]} isAnimationActive={false} />
              <Bar dataKey="video" name={VIDEO_LABEL} stackId={stacked ? "a" : undefined} fill={FORMAT_COLORS.video} radius={[3, 3, 0, 0]} isAnimationActive={false} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </Panel>
  )
}
