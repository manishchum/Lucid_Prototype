"use client"

import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { fetchWithAuth } from "@/lib/fetch-with-auth"
import { formatCount, formatDuration, formatPct, hourLabel, shortDay } from "@/lib/insights-format"
import { toApiParams } from "@/lib/insights-query"
import { pivotDaily } from "./TrendSection"
import { FORMAT_COLORS, type InsightsQuery, type ModuleDetail } from "./types"

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL

export function DrilldownBody({ detail }: { detail: ModuleDetail }) {
  const daily = useMemo(() => pivotDaily(detail.daily, "sessions"), [detail.daily])
  const hours = useMemo(() => {
    const rows = Array.from({ length: 24 }, (_, h) => ({ hour: h, podcast: 0, video: 0 }))
    for (const x of detail.hours) if (x.hour >= 0 && x.hour <= 23) rows[x.hour][x.content_type] += x.sessions
    return rows
  }, [detail.hours])
  const hasHours = detail.hours.some((h) => h.sessions > 0)

  return (
    <div className="space-y-5">
      <section aria-labelledby="dd-format">
        <h3 id="dd-format" className="mb-2 text-sm font-semibold text-slate-900">By format</h3>
        {detail.by_format.length === 0 ? (
          <p className="text-sm text-slate-500">No sessions for this module in this range.</p>
        ) : (
          <div className="grid gap-3 sm:grid-cols-2">
            {detail.by_format.map((f) => (
              <Card key={f.content_type} className="border-slate-200">
                <CardContent className="space-y-1 p-3 text-sm">
                  <div className="flex items-center gap-1.5 font-medium text-slate-900">
                    <span className="h-2 w-2 rounded-full" style={{ background: FORMAT_COLORS[f.content_type] }} />
                    {f.content_type === "podcast" ? "Podcast" : "Video"}
                  </div>
                  <div className="tabular-nums text-slate-600">{formatCount(f.learners)} learners · {formatCount(f.sessions)} sessions</div>
                  <div className="tabular-nums text-slate-600">Time {formatDuration(f.total_seconds)}</div>
                  <div className="tabular-nums text-slate-600">Avg % watched {formatPct(f.avg_watched_pct, 0)}</div>
                  <div className="tabular-nums text-slate-600">Avg furthest point {formatPct(f.avg_progress_pct, 0)}</div>
                  <div className="tabular-nums text-slate-600">% completed {formatPct(f.completion_pct, 0)}</div>
                </CardContent>
              </Card>
            ))}
          </div>
        )}
      </section>

      <section aria-labelledby="dd-lang">
        <h3 id="dd-lang" className="mb-2 text-sm font-semibold text-slate-900">Languages</h3>
        {detail.languages.length === 0 ? <p className="text-sm text-slate-500">No language data.</p> : (
          <ul className="space-y-1 text-sm text-slate-600">
            {detail.languages.map((l) => (
              <li key={`${l.language}-${l.content_type}`} className="tabular-nums">
                {l.language} ({l.content_type}): {formatCount(l.learners)} learners, {formatCount(l.sessions)} sessions, {formatPct(l.avg_watched_pct, 0)} watched
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="dd-surf">
        <h3 id="dd-surf" className="mb-2 text-sm font-semibold text-slate-900">Platforms</h3>
        {detail.surfaces.length === 0 ? <p className="text-sm text-slate-500">No platform data.</p> : (
          <ul className="space-y-1 text-sm text-slate-600">
            {detail.surfaces.map((s) => (
              <li key={`${s.surface}-${s.content_type}`} className="tabular-nums">
                {s.surface === "web" ? "Web" : "Mobile"} ({s.content_type}): {formatCount(s.sessions)} sessions, {formatCount(s.learners)} learners
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="dd-daily">
        <h3 id="dd-daily" className="mb-2 text-sm font-semibold text-slate-900">Sessions per day</h3>
        {daily.length === 0 ? <p className="text-sm text-slate-500">No sessions in this range.</p> : (
          <div className="h-44">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={daily} margin={{ top: 4, right: 4, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="day" tickFormatter={shortDay} tickLine={false} minTickGap={20} />
                <YAxis allowDecimals={false} tickLine={false} />
                <Tooltip labelFormatter={(d) => shortDay(String(d))} />
                <Legend />
                <Bar dataKey="podcast" name="Podcast" stackId="a" fill={FORMAT_COLORS.podcast} />
                <Bar dataKey="video" name="Video" stackId="a" fill={FORMAT_COLORS.video} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      <section aria-labelledby="dd-hours">
        <h3 id="dd-hours" className="mb-2 text-sm font-semibold text-slate-900">Sessions by hour ({detail.meta.timezone})</h3>
        {!hasHours ? <p className="text-sm text-slate-500">No sessions in this range.</p> : (
          <div className="h-44">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={hours} margin={{ top: 4, right: 4, left: -16, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="hour" tickFormatter={(h) => String(h).padStart(2, "0")} tickLine={false} interval={2} />
                <YAxis allowDecimals={false} tickLine={false} />
                <Tooltip labelFormatter={(h) => hourLabel(Number(h))} />
                <Legend />
                <Bar dataKey="podcast" name="Podcast" stackId="a" fill={FORMAT_COLORS.podcast} />
                <Bar dataKey="video" name="Video" stackId="a" fill={FORMAT_COLORS.video} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>
    </div>
  )
}

export function DrilldownSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-busy="true" aria-label="Loading module details">
      <Skeleton className="h-4 w-24" />
      <div className="grid gap-3 sm:grid-cols-2"><Skeleton className="h-28" /><Skeleton className="h-28" /></div>
      <Skeleton className="h-4 w-24" />
      <Skeleton className="h-16 w-full" />
      <Skeleton className="h-44 w-full" />
      <Skeleton className="h-44 w-full" />
      <span className="sr-only">Loading module details…</span>
    </div>
  )
}

interface Props {
  module: { id: string; title: string | null } | null
  query: InsightsQuery
  onClose: () => void
}

export function ModuleDrilldown({ module, query, onClose }: Props) {
  const [detail, setDetail] = useState<ModuleDetail | null>(null)
  const [state, setState] = useState<"loading" | "ready" | "error">("loading")
  const [message, setMessage] = useState("")
  const requestId = useRef(0)

  const load = useCallback(async (id: string, q: InsightsQuery) => {
    const rid = ++requestId.current
    setState("loading")
    setDetail(null)
    try {
      const res = await fetchWithAuth(`${API_BASE}/api/developer/insights/modules/${encodeURIComponent(id)}?${toApiParams(q).toString()}`)
      if (rid !== requestId.current) return
      if (!res.ok) {
        setMessage(res.status === 403 ? "You no longer have access to this page." : "Could not load this module. Please try again.")
        setState("error")
        return
      }
      const body = (await res.json()) as ModuleDetail
      if (rid !== requestId.current) return
      setDetail(body)
      setState("ready")
    } catch {
      if (rid !== requestId.current) return
      setMessage("Network problem while loading this module. Please try again.")
      setState("error")
    }
  }, [])

  useEffect(() => {
    if (module) load(module.id, query)
    else requestId.current++ // invalidate any request still in flight
  }, [module, query, load])

  return (
    <Sheet open={!!module} onOpenChange={(o) => { if (!o) onClose() }}>
      <SheetContent side="right" className="w-full overflow-y-auto sm:max-w-xl">
        <SheetHeader>
          <SheetTitle>{module?.title || "Untitled module"}</SheetTitle>
          <SheetDescription>Same filters as the page: company, platform, language, dates and timezone.</SheetDescription>
        </SheetHeader>
        <div className="mt-4">
          {state === "loading" && <DrilldownSkeleton />}
          {state === "error" && (
            <Alert variant="destructive">
              <AlertDescription className="flex flex-wrap items-center gap-3">
                {message}
                {module && <Button size="sm" variant="outline" onClick={() => load(module.id, query)}>Try again</Button>}
              </AlertDescription>
            </Alert>
          )}
          {state === "ready" && detail && <DrilldownBody detail={detail} />}
        </div>
      </SheetContent>
    </Sheet>
  )
}
