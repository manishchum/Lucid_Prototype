"use client"

import { useCallback, useEffect, useRef, useState } from "react"
import { useRouter } from "next/navigation"
import { BarChart3, RefreshCw, ShieldCheck } from "lucide-react"

import { useAuth } from "@/contexts/auth-context"
import { fetchWithAuth } from "@/lib/fetch-with-auth"
import { formatDateRange } from "@/lib/insights-format"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { ComparisonCharts } from "@/components/developer-insights/ComparisonCharts"
import { ConsumptionSection } from "@/components/developer-insights/ConsumptionSection"
import { DurationSection } from "@/components/developer-insights/DurationSection"
import { FilterBar } from "@/components/developer-insights/FilterBar"
import { MeasureNote } from "@/components/developer-insights/MeasureNote"
import { OutcomesSection } from "@/components/developer-insights/OutcomesSection"
import { PeakTimesSection } from "@/components/developer-insights/PeakTimesSection"
import { SummarySection } from "@/components/developer-insights/SummarySection"
import type { ContentInsights, InsightsFilters, InsightsQuery } from "@/components/developer-insights/types"

const API_BASE = process.env.NEXT_PUBLIC_BACKEND_URL

type LoadState = "idle" | "loading" | "ready" | "error" | "forbidden"

function AccessDenied({ onHome }: { onHome: () => void }) {
  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4">
      <Card className="w-full max-w-lg border-slate-200 shadow-lg">
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-slate-900">
            <ShieldCheck className="h-5 w-5 text-slate-700" />
            Access denied
          </CardTitle>
          <CardDescription>This page is restricted to internal developers.</CardDescription>
        </CardHeader>
        <CardContent>
          <Button onClick={onHome} className="w-full">Go back</Button>
        </CardContent>
      </Card>
    </div>
  )
}

function LoadingSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading insights">
      <div className="grid gap-4 md:grid-cols-3">
        {[0, 1, 2].map((i) => <Skeleton key={i} className="h-40 rounded-xl" />)}
      </div>
      <Skeleton className="h-64 rounded-xl" />
      <Skeleton className="h-64 rounded-xl" />
    </div>
  )
}

export default function DeveloperInsightsPage() {
  const router = useRouter()
  const { user, loading: authLoading, isDeveloper } = useAuth()

  const [query, setQuery] = useState<InsightsQuery>({ companyId: "all", days: 30, surface: "all" })
  const [filters, setFilters] = useState<InsightsFilters | null>(null)
  const [data, setData] = useState<ContentInsights | null>(null)
  const [state, setState] = useState<LoadState>("idle")
  const [message, setMessage] = useState("")
  const requestId = useRef(0)

  const allowed = !authLoading && !!user && isDeveloper

  // Load the company list once.
  useEffect(() => {
    if (!allowed) return
    let cancelled = false
    ;(async () => {
      try {
        const res = await fetchWithAuth(`${API_BASE}/api/developer/insights/filters`)
        if (res.status === 403) { if (!cancelled) setState("forbidden"); return }
        if (res.ok && !cancelled) setFilters(await res.json())
      } catch {
        /* the company list is optional: the page still works with "All companies" */
      }
    })()
    return () => { cancelled = true }
  }, [allowed])

  const load = useCallback(async (q: InsightsQuery) => {
    const id = ++requestId.current
    setState("loading")
    setMessage("")
    try {
      const params = new URLSearchParams({ days: String(q.days) })
      if (q.companyId !== "all") params.set("company_id", q.companyId)
      if (q.surface !== "all") params.set("surface", q.surface)
      const res = await fetchWithAuth(`${API_BASE}/api/developer/insights/content?${params.toString()}`)
      if (id !== requestId.current) return // a newer request superseded this one
      if (res.status === 403) { setState("forbidden"); return }
      if (!res.ok) {
        setMessage(res.status === 422 ? "Those filters are not valid." : "Could not load the insights. Please try again.")
        setState("error")
        return
      }
      setData(await res.json())
      setState("ready")
    } catch {
      if (id !== requestId.current) return
      setMessage("Network problem while loading the insights. Please try again.")
      setState("error")
    }
  }, [])

  useEffect(() => {
    if (allowed) load(query)
  }, [allowed, query, load])

  if (authLoading) {
    return <div className="mx-auto max-w-7xl p-6"><LoadingSkeleton /></div>
  }
  if (!allowed || state === "forbidden") {
    return <AccessDenied onHome={() => router.replace("/")} />
  }

  const empty = state === "ready" && data !== null && data.summary.all.sessions === 0

  return (
    <div className="min-h-screen bg-slate-50">
      <div className="mx-auto max-w-7xl space-y-6 px-4 py-6 md:px-6 lg:px-8">
        <header className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="flex items-center gap-2 text-2xl font-semibold text-slate-900">
              <BarChart3 className="h-6 w-6 text-indigo-500" />
              Content insights
            </h1>
            <p className="mt-1 text-sm text-slate-500">
              How podcasts and explainer videos are consumed.{" "}
              {data && state !== "error" && <>Data for {formatDateRange(data.meta.from, data.meta.to)} · times in IST.</>}
            </p>
          </div>
          <Button variant="outline" size="sm" onClick={() => load(query)} disabled={state === "loading"}>
            <RefreshCw className={`mr-2 h-4 w-4 ${state === "loading" ? "animate-spin" : ""}`} />
            Refresh
          </Button>
        </header>

        <Card className="border-slate-200">
          <CardContent className="p-4">
            <FilterBar filters={filters} query={query} onChange={setQuery} disabled={state === "loading"} />
          </CardContent>
        </Card>

        <MeasureNote />

        {state === "error" && (
          <Alert variant="destructive">
            <AlertTitle>Something went wrong</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center gap-3">
              {message}
              <Button size="sm" variant="outline" onClick={() => load(query)}>Try again</Button>
            </AlertDescription>
          </Alert>
        )}

        {state === "loading" && !data && <LoadingSkeleton />}

        {data && state !== "error" && (
          <div className={state === "loading" ? "space-y-8 opacity-60 transition-opacity" : "space-y-8"}>
            {empty ? (
              <Card className="border-slate-200">
                <CardContent className="p-8 text-center text-sm text-slate-600">
                  No podcast or video sessions in this range. Try a longer date range, another company, or both
                  platforms. Sessions appear about 10 minutes after a learner stops.
                </CardContent>
              </Card>
            ) : (
              <>
                <SummarySection data={data} />
                <ComparisonCharts data={data} />
                <ConsumptionSection modules={data.modules} />
                <DurationSection modules={data.modules} />
                <PeakTimesSection cells={data.peak_times} />
                <OutcomesSection outcomes={data.outcomes} />
              </>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
