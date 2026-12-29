"use client"

import { Headphones, PlayCircle, Users } from "lucide-react"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import type { ContentInsights, SummaryStats } from "./types"

/** Total time / learners (the summary payload has no per-learner field). */
function perLearner(s: SummaryStats): number | null {
  return s.learners > 0 ? s.total_seconds / s.learners : null
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <div className="text-xs text-slate-500">{label}</div>
      <div className="text-lg font-semibold text-slate-900 tabular-nums">{value}</div>
    </div>
  )
}

function SummaryCard({ title, icon, stats, accent }: { title: string; icon: React.ReactNode; stats: SummaryStats; accent: string }) {
  return (
    <Card className="border-slate-200">
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base text-slate-900">
          <span className={accent}>{icon}</span>
          {title}
        </CardTitle>
      </CardHeader>
      <CardContent className="grid grid-cols-2 gap-4">
        <Stat label="Learners" value={formatCount(stats.learners)} />
        <Stat label="Sessions" value={formatCount(stats.sessions)} />
        <Stat label="Total time" value={formatDuration(stats.total_seconds)} />
        <Stat label="Avg per session" value={formatDuration(stats.avg_seconds)} />
        <Stat label="Avg time per learner" value={formatDuration(perLearner(stats))} />
        <Stat label="% of learners who completed" value={formatPct(stats.completion_pct, 1)} />
        <Stat label="Avg % watched" value={formatPct(stats.avg_watched_pct, 1)} />
        <Stat label="Avg furthest point" value={formatPct(stats.avg_progress_pct, 1)} />
      </CardContent>
    </Card>
  )
}

export function SummarySection({ data }: { data: ContentInsights }) {
  const { podcast, video, all } = data.summary
  return (
    <section className="space-y-3" aria-labelledby="summary-heading">
      <div>
        <h2 id="summary-heading" className="text-lg font-semibold text-slate-900">
          Podcast vs video
        </h2>
        <p className="text-sm text-slate-500">Headline numbers for the selected filters.</p>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        <SummaryCard title="Podcast" icon={<Headphones className="h-5 w-5" />} stats={podcast} accent="text-indigo-500" />
        <SummaryCard title="Explainer video" icon={<PlayCircle className="h-5 w-5" />} stats={video} accent="text-amber-500" />
        <Card className="border-slate-200">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base text-slate-900">
              <Users className="h-5 w-5 text-slate-500" />
              Combined
            </CardTitle>
            <CardDescription>A learner who used both is counted once.</CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-4">
            <Stat label="Learners" value={formatCount(all.learners)} />
            <Stat label="Sessions" value={formatCount(all.sessions)} />
            <Stat label="Total time" value={formatDuration(all.total_seconds)} />
            <Stat label="Avg time per learner" value={formatDuration(perLearner(all))} />
            <Stat label="% of learners who completed" value={formatPct(all.completion_pct, 1)} />
          </CardContent>
        </Card>
      </div>
    </section>
  )
}
