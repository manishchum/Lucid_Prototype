"use client"

import { Headphones, PlayCircle, Users } from "lucide-react"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL, type Term } from "@/lib/insights-terms"
import { InfoHint } from "./InfoHint"
import type { ContentInsights, SummaryStats } from "./types"

/** Total time / learners (the summary payload has no per-learner field). */
function perLearner(s: SummaryStats): number | null {
  return s.learners > 0 ? s.total_seconds / s.learners : null
}

function Stat({ term, value }: { term: Term; value: string }) {
  return (
    <div>
      <div className="flex items-center gap-1 text-xs text-slate-500">
        {term.label}
        <InfoHint text={term.hint} />
      </div>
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
        <Stat term={TERMS.learners} value={formatCount(stats.learners)} />
        <Stat term={TERMS.plays} value={formatCount(stats.sessions)} />
        <Stat term={TERMS.totalTime} value={formatDuration(stats.total_seconds)} />
        <Stat term={TERMS.avgPlayLength} value={formatDuration(stats.avg_seconds)} />
        <Stat term={TERMS.timePerLearner} value={formatDuration(perLearner(stats))} />
        <Stat term={TERMS.finished} value={formatPct(stats.completion_pct, 1)} />
        <Stat term={TERMS.actuallyPlayed} value={formatPct(stats.avg_watched_pct, 1)} />
        <Stat term={TERMS.gotAsFar} value={formatPct(stats.avg_progress_pct, 1)} />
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
          Podcast vs explainer video
        </h2>
        <p className="text-sm text-slate-500">The big picture for the filters you picked. Hover the (i) next to any label for a plain explanation.</p>
      </div>
      <div className="grid gap-4 md:grid-cols-3">
        <SummaryCard title={PODCAST_LABEL} icon={<Headphones className="h-5 w-5" />} stats={podcast} accent="text-indigo-500" />
        <SummaryCard title={VIDEO_LABEL} icon={<PlayCircle className="h-5 w-5" />} stats={video} accent="text-amber-500" />
        <Card className="border-slate-200">
          <CardHeader className="pb-3">
            <CardTitle className="flex items-center gap-2 text-base text-slate-900">
              <Users className="h-5 w-5 text-slate-500" />
              Both together
            </CardTitle>
            <CardDescription>A learner who used both is counted once.</CardDescription>
          </CardHeader>
          <CardContent className="grid grid-cols-2 gap-4">
            <Stat term={TERMS.learners} value={formatCount(all.learners)} />
            <Stat term={TERMS.plays} value={formatCount(all.sessions)} />
            <Stat term={TERMS.totalTime} value={formatDuration(all.total_seconds)} />
            <Stat term={TERMS.timePerLearner} value={formatDuration(perLearner(all))} />
            <Stat term={TERMS.finished} value={formatPct(all.completion_pct, 1)} />
          </CardContent>
        </Card>
      </div>
    </section>
  )
}
