"use client"

import { AlertTriangle } from "lucide-react"
import { formatCount, formatDateTimeTz, formatDateTz, hoursSince, relativeTime, shortDay, staleLabel } from "@/lib/insights-format"
import { platformLabel } from "@/lib/insights-terms"
import { Panel } from "./Panel"
import type { InsightsHealth, InsightsMeta } from "./types"

export const STALE_HOURS = 48

function Item({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="space-y-1">
      <div className="text-xs text-slate-500">{label}</div>
      {children}
    </div>
  )
}

/** "Is data coming in?" card: when the last play arrived, how much arrives per day, and from where. */
export function HealthStrip({ health, meta, now }: { health: InsightsHealth; meta: InsightsMeta; now?: Date }) {
  const tz = meta.timezone
  const hours = hoursSince(health.last_received_at, now)
  const stale = hours !== null && hours > STALE_HOURS
  const perDay = health.per_day ?? []
  const maxDay = Math.max(1, ...perDay.map((d) => d.sessions))
  const versions = health.by_app_version ?? []
  const surfaces = health.by_surface ?? []
  const surfaceTotal = surfaces.reduce((n, s) => n + s.sessions, 0)

  return (
    <Panel id="health-heading" title="Is data coming in?" description="Checks that plays are being recorded.">
      <div className="space-y-4 text-[13px]">
        <Item label="Last play recorded">
          {health.last_received_at ? (
            <div>
              <span className="font-semibold text-slate-900">{relativeTime(health.last_received_at, now)}</span>
              <span className="text-slate-500"> · {formatDateTimeTz(health.last_received_at, tz)}</span>
            </div>
          ) : (
            <div className="font-semibold text-slate-900">Nothing recorded yet</div>
          )}
          {stale && hours !== null && (
            <div className="mt-1 flex items-start gap-1 text-xs text-amber-700" role="status">
              <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
              Nothing new for {staleLabel(hours)}. If you expect activity, ask the tech team to check.
            </div>
          )}
        </Item>

        <Item label="Plays per day, last 14 days">
          {perDay.length === 0 ? (
            <div className="text-slate-400">–</div>
          ) : (
            <div className="flex h-12 items-end gap-1" role="img"
              aria-label={`Plays per day: ${perDay.map((d) => `${shortDay(d.day)} ${d.sessions}`).join(", ")}`}>
              {perDay.map((d) => (
                <div key={d.day} title={`${shortDay(d.day)}: ${d.sessions}`} className="w-full max-w-3 flex-1 rounded-sm bg-indigo-400"
                  style={{ height: `${Math.max(d.sessions > 0 ? 8 : 3, (d.sessions / maxDay) * 100)}%`, opacity: d.sessions > 0 ? 1 : 0.3 }} />
              ))}
            </div>
          )}
        </Item>

        <Item label="Where it was played">
          {surfaces.length === 0 ? (
            <div className="text-slate-400">–</div>
          ) : (
            <ul className="space-y-1.5">
              {surfaces.map((s) => (
                <li key={s.surface} className="flex items-center gap-2 tabular-nums">
                  <span className="w-24 text-slate-700">{platformLabel(s.surface)}</span>
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100">
                    <div className="h-full rounded-full bg-indigo-600" style={{ width: `${surfaceTotal ? (s.sessions / surfaceTotal) * 100 : 0}%` }} />
                  </div>
                  <span className="w-12 text-right text-slate-700">{formatCount(s.sessions)}</span>
                </li>
              ))}
            </ul>
          )}
          {versions.length > 0 && (
            <details className="mt-2 text-xs text-slate-600">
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
        </Item>

        <Item label="Recording started">
          <div>
            <span className="font-semibold text-slate-900">{meta.tracking_started_at ? formatDateTz(meta.tracking_started_at, tz) : "–"}</span>
            <span className="text-slate-500"> · there is no data from before this date</span>
          </div>
        </Item>
      </div>
    </Panel>
  )
}
