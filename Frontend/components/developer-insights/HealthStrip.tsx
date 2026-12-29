"use client"

import { AlertTriangle } from "lucide-react"
import { Card, CardContent } from "@/components/ui/card"
import { formatCount, formatDateTimeTz, formatDateTz, hoursSince, relativeTime, shortDay, staleLabel } from "@/lib/insights-format"
import { platformLabel } from "@/lib/insights-terms"
import type { InsightsHealth, InsightsMeta } from "./types"

export const STALE_HOURS = 48

export function HealthStrip({ health, meta, now }: { health: InsightsHealth; meta: InsightsMeta; now?: Date }) {
  const tz = meta.timezone
  const hours = hoursSince(health.last_received_at, now)
  const stale = hours !== null && hours > STALE_HOURS
  const perDay = health.per_day ?? []
  const maxDay = Math.max(1, ...perDay.map((d) => d.sessions))
  const versions = health.by_app_version ?? []

  return (
    <section aria-labelledby="health-heading">
      <h2 id="health-heading" className="sr-only">Is data coming in?</h2>
      <Card className="border-slate-200">
        <CardContent className="grid gap-4 p-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <div className="text-xs text-slate-500">Last play recorded</div>
            {health.last_received_at ? (
              <>
                <div className="text-sm font-semibold text-slate-900">{relativeTime(health.last_received_at, now)}</div>
                <div className="text-xs text-slate-500">{formatDateTimeTz(health.last_received_at, tz)}</div>
              </>
            ) : (
              <div className="text-sm font-semibold text-slate-900">Nothing recorded yet</div>
            )}
            {stale && hours !== null && (
              <div className="mt-1 flex items-center gap-1 text-xs text-amber-700" role="status">
                <AlertTriangle className="h-3 w-3" />
                Nothing new for {staleLabel(hours)}. If you expect activity, ask the tech team to check.
              </div>
            )}
          </div>

          <div>
            <div className="text-xs text-slate-500">Plays per day, last 14 days</div>
            {perDay.length === 0 ? (
              <div className="text-sm text-slate-400">–</div>
            ) : (
              <div className="mt-1 flex h-10 items-end gap-0.5" role="img"
                aria-label={`Plays per day: ${perDay.map((d) => `${shortDay(d.day)} ${d.sessions}`).join(", ")}`}>
                {perDay.map((d) => (
                  <div key={d.day} title={`${shortDay(d.day)}: ${d.sessions}`} className="w-2 rounded-sm bg-indigo-400"
                    style={{ height: `${Math.max(d.sessions > 0 ? 8 : 2, (d.sessions / maxDay) * 100)}%`, opacity: d.sessions > 0 ? 1 : 0.3 }} />
                ))}
              </div>
            )}
          </div>

          <div>
            <div className="text-xs text-slate-500">Where it was played</div>
            {(health.by_surface ?? []).length === 0 ? (
              <div className="text-sm text-slate-400">–</div>
            ) : (
              <ul className="text-sm text-slate-900">
                {health.by_surface.map((s) => (
                  <li key={s.surface} className="tabular-nums">{platformLabel(s.surface)}: {formatCount(s.sessions)}</li>
                ))}
              </ul>
            )}
            {versions.length > 0 && (
              <details className="mt-1 text-xs text-slate-600">
                <summary className="cursor-pointer">By app version</summary>
                <ul className="mt-1 space-y-0.5">
                  {versions.map((v, i) => (
                    <li key={`${v.surface}-${v.app_version}-${i}`} className="tabular-nums">
                      {platformLabel(v.surface)}, version {v.app_version ?? "unknown"}: {formatCount(v.sessions)}
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>

          <div>
            <div className="text-xs text-slate-500">Recording started</div>
            <div className="text-sm font-semibold text-slate-900">
              {meta.tracking_started_at ? formatDateTz(meta.tracking_started_at, tz) : "–"}
            </div>
            <div className="text-xs text-slate-500">There is no data from before this date.</div>
          </div>
        </CardContent>
      </Card>
    </section>
  )
}
