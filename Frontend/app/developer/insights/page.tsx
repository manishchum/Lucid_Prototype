"use client"

import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react"
import { usePathname, useRouter, useSearchParams } from "next/navigation"
import { BarChart3, RefreshCw } from "lucide-react"

import { useAuth } from "@/contexts/auth-context"
import { fetchWithAuth } from "@/lib/fetch-with-auth"
import { formatDateRange } from "@/lib/insights-format"
import { parseQuery, serializeQuery, toApiParams } from "@/lib/insights-query"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { AccessDenied, extractDeniedCode } from "@/components/developer-insights/AccessDenied"
import { CompareTable } from "@/components/developer-insights/CompareTable"
import { ExportReport } from "@/components/developer-insights/ExportReport"
import { FilterBar } from "@/components/developer-insights/FilterBar"
import { HealthStrip } from "@/components/developer-insights/HealthStrip"
import { InsightsSkeleton } from "@/components/developer-insights/InsightsSkeleton"
import { LanguageSection } from "@/components/developer-insights/LanguageSection"
import { MeasureNote } from "@/components/developer-insights/MeasureNote"
import { ModulesSection } from "@/components/developer-insights/ModulesSection"
import { ModuleDrilldown } from "@/components/developer-insights/ModuleDrilldown"
import { OutcomesSection } from "@/components/developer-insights/OutcomesSection"
import { PeakTimesSection } from "@/components/developer-insights/PeakTimesSection"
import { TrendSection } from "@/components/developer-insights/TrendSection"
import { UnconsumedSection } from "@/components/developer-insights/UnconsumedSection"
import type { ContentInsights, InsightsFilters, InsightsQuery } from "@/components/developer-insights/types"

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL

type LoadState = "idle" | "loading" | "ready" | "error" | "forbidden"

function InsightsPage() {
  const router = useRouter()
  const pathname = usePathname()
  const searchParams = useSearchParams()
  const { user, loading: authLoading, isDeveloper } = useAuth()

  const [filters, setFilters] = useState<InsightsFilters | null>(null)
  const [data, setData] = useState<ContentInsights | null>(null)
  const [state, setState] = useState<LoadState>("idle")
  const [message, setMessage] = useState("")
  const [deniedCode, setDeniedCode] = useState<string | null>(null)
  const [selected, setSelected] = useState<{ id: string; title: string | null } | null>(null)
  const requestId = useRef(0)

  const allowed = !authLoading && !!user && isDeveloper

  // The URL is the source of truth for the filters (shareable). Invalid values fall back to defaults.
  const paramString = searchParams.toString()
  const maxRange = filters?.max_range_days
  const presetKey = filters?.days?.join(",")
  const query = useMemo<InsightsQuery>(
    () => parseQuery(new URLSearchParams(paramString), { maxRangeDays: maxRange, presets: filters?.days }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [paramString, maxRange, presetKey],
  )
  const queryKey = serializeQuery(query).toString()

  const setQuery = useCallback((next: InsightsQuery) => {
    const qs = serializeQuery(next).toString()
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
  }, [router, pathname])

  const deny = useCallback(async (res: Response) => {
    let code: string | null = null
    try { code = extractDeniedCode(await res.json()) } catch { /* body is optional */ }
    setDeniedCode(code)
    setState("forbidden")
  }, [])

  // Load the filter options once.
  useEffect(() => {
    if (!allowed) return
    let cancelled = false
    ;(async () => {
      try {
        const res = await fetchWithAuth(`${API_BASE}/api/developer/insights/filters`)
        if (cancelled) return
        if (res.status === 403) { await deny(res); return }
        if (res.ok) setFilters(await res.json())
      } catch {
        /* the options are optional: the page still works with the defaults */
      }
    })()
    return () => { cancelled = true }
  }, [allowed, deny])

  const load = useCallback(async (q: InsightsQuery) => {
    const id = ++requestId.current
    setState("loading")
    setMessage("")
    try {
      const res = await fetchWithAuth(`${API_BASE}/api/developer/insights/content?${toApiParams(q).toString()}`)
      if (id !== requestId.current) return // a newer request superseded this one
      if (res.status === 403) { await deny(res); return }
      if (!res.ok) {
        setMessage(res.status === 422 ? "Those dates or filters aren't valid. Please change them and try again." : "We couldn't load the data. Please try again in a moment.")
        setState("error")
        return
      }
      const body = (await res.json()) as ContentInsights
      if (id !== requestId.current) return
      setData(body)
      setState("ready")
    } catch {
      if (id !== requestId.current) return
      setMessage("We couldn't reach the server. Check your connection and try again.")
      setState("error")
    }
  }, [deny])

  useEffect(() => {
    if (allowed) load(query)
    // queryKey is the stable identity of the query
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [allowed, queryKey, load])

  if (authLoading) {
    return <div className="mx-auto max-w-7xl p-6"><InsightsSkeleton /></div>
  }
  if (!allowed || state === "forbidden") {
    return <AccessDenied code={deniedCode} onHome={() => router.replace("/")} />
  }

  // Skeleton on the very first render too (state is "idle" for one tick), and on every refetch.
  const showSkeleton = state === "loading" || (state === "idle" && !data)
  const empty = state === "ready" && data !== null && data.summary.all.sessions === 0
  const tz = data?.meta.timezone ?? query.tz
  const tzLabel = filters?.timezones?.find((t) => t.id === tz)?.label

  const openGuide = (e: React.MouseEvent) => {
    e.preventDefault()
    const el = document.getElementById("how-measured") as HTMLDetailsElement | null
    if (!el) return
    el.open = true
    el.scrollIntoView({ behavior: "smooth", block: "start" })
  }

  return (
    <div className="min-h-screen bg-slate-50">
      <div className="mx-auto max-w-[1240px] space-y-4 px-4 py-8 md:px-6">
        <header className="space-y-5">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div className="space-y-1.5">
              <h1 className="flex items-center gap-2 text-2xl font-semibold tracking-tight text-slate-900">
                <BarChart3 className="h-6 w-6 text-indigo-500" />
                Content insights
              </h1>
              <p className="text-sm text-slate-500">
                How learners use podcasts and explainer videos.{" "}
                {data && state !== "error" && <>Showing {formatDateRange(data.meta.from, data.meta.to, tz)} · times shown in {tzLabel ?? tz}.</>}
              </p>
            </div>
            <div className="flex items-center gap-3">
              <a href="#how-measured" onClick={openGuide} className="text-sm text-indigo-700 hover:underline">How this is measured</a>
              <ExportReport data={data} query={query} filters={filters} disabled={state !== "ready" || empty} />
              <Button variant="outline" size="sm" onClick={() => load(query)} disabled={state === "loading"}>
                <RefreshCw className={`mr-2 h-4 w-4 ${state === "loading" ? "animate-spin" : ""}`} />
                Refresh
              </Button>
            </div>
          </div>
          <FilterBar filters={filters} query={query} onChange={setQuery} disabled={state === "loading"} />
        </header>

        {state === "error" && (
          <Alert variant="destructive">
            <AlertTitle>We couldn&apos;t load the data</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center gap-3">
              {message}
              <Button size="sm" variant="outline" onClick={() => load(query)}>Try again</Button>
            </AlertDescription>
          </Alert>
        )}

        {showSkeleton && <InsightsSkeleton />}

        {data && state === "ready" && (
          <div className="space-y-4">
            {empty ? (
              <>
                <Card className="rounded-2xl border-slate-200">
                  <CardContent className="p-8 text-center text-sm text-slate-600">
                    Nothing was played in this time period. Try a longer time period, another company, or both mobile app and website. A play shows up a few minutes after the learner stops.
                  </CardContent>
                </Card>
                <HealthStrip health={data.health} meta={data.meta} />
              </>
            ) : (
              <>
                <div className="grid gap-4 lg:grid-cols-2">
                  <CompareTable data={data} />
                  <TrendSection daily={data.daily} />
                </div>
                <ModulesSection modules={data.modules} onSelectModule={(m) => setSelected({ id: m.processed_module_id, title: m.module_title })} />
                <div className="grid gap-4 lg:grid-cols-2">
                  <PeakTimesSection cells={data.peak_times} weekdayCounts={data.weekday_counts} timezone={tz} timezoneLabel={tzLabel} />
                  <LanguageSection rows={data.languages} />
                </div>
                <OutcomesSection outcomes={data.outcomes} />
                <div className="grid gap-4 lg:grid-cols-2">
                  <UnconsumedSection rows={data.unconsumed} />
                  <HealthStrip health={data.health} meta={data.meta} />
                </div>
              </>
            )}
          </div>
        )}

        <MeasureNote
          id="how-measured"
          trackingStartedAt={data?.meta.tracking_started_at}
          timezone={tz}
          timezoneLabel={tzLabel}
          excludeInternal={query.excludeInternal}
        />
      </div>

      <ModuleDrilldown module={selected} query={query} onClose={() => setSelected(null)} />
    </div>
  )
}

export default function DeveloperInsightsPage() {
  return (
    <Suspense fallback={<div className="mx-auto max-w-7xl p-6"><InsightsSkeleton /></div>}>
      <InsightsPage />
    </Suspense>
  )
}
