"use client"

import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL } from "@/lib/insights-terms"
import { FORMAT_COLORS, type ContentInsights } from "./types"

export function ComparisonCharts({ data }: { data: ContentInsights }) {
  const { podcast, video } = data.summary
  const hasData = podcast.sessions + video.sessions > 0

  const counts = [
    { metric: TERMS.learners.label, podcast: podcast.learners, video: video.learners },
    { metric: TERMS.plays.label, podcast: podcast.sessions, video: video.sessions },
  ]
  const percents = [
    { metric: TERMS.finished.label, podcast: podcast.completion_pct ?? 0, video: video.completion_pct ?? 0 },
    { metric: TERMS.actuallyPlayed.label, podcast: podcast.avg_watched_pct ?? 0, video: video.avg_watched_pct ?? 0 },
    { metric: TERMS.gotAsFar.label, podcast: podcast.avg_progress_pct ?? 0, video: video.avg_progress_pct ?? 0 },
  ]

  if (!hasData) return null

  return (
    <div className="grid gap-4 md:grid-cols-2">
      <Card className="border-slate-200">
        <CardHeader className="pb-2">
          <CardTitle className="text-base text-slate-900">People and plays</CardTitle>
          <CardDescription>How many learners and plays the podcast and the explainer video each got.</CardDescription>
        </CardHeader>
        <CardContent className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={counts} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="metric" tickLine={false} />
              <YAxis allowDecimals={false} tickLine={false} />
              <Tooltip />
              <Legend />
              <Bar dataKey="podcast" name={PODCAST_LABEL} fill={FORMAT_COLORS.podcast} radius={[4, 4, 0, 0]} />
              <Bar dataKey="video" name={VIDEO_LABEL} fill={FORMAT_COLORS.video} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </CardContent>
      </Card>

      <Card className="border-slate-200">
        <CardHeader className="pb-2">
          <CardTitle className="text-base text-slate-900">How much people get through</CardTitle>
          <CardDescription>Share of learners who finished, how much they actually played, and how far they got.</CardDescription>
        </CardHeader>
        <CardContent className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={percents} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" vertical={false} />
              <XAxis dataKey="metric" tickLine={false} />
              <YAxis domain={[0, 100]} tickFormatter={(v) => `${v}%`} tickLine={false} />
              <Tooltip formatter={(v: number) => `${Number(v).toFixed(1)}%`} />
              <Legend />
              <Bar dataKey="podcast" name={PODCAST_LABEL} fill={FORMAT_COLORS.podcast} radius={[4, 4, 0, 0]} />
              <Bar dataKey="video" name={VIDEO_LABEL} fill={FORMAT_COLORS.video} radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </CardContent>
      </Card>
    </div>
  )
}
