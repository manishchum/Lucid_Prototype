"use client"

import { useEffect, useState } from "react"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { languageLabel } from "@/lib/insights-format"
import { DAY_PRESETS, DEFAULT_MAX_RANGE_DAYS, DEFAULT_TZ, validateRange } from "@/lib/insights-query"
import type { InsightsFilters, InsightsQuery } from "./types"

interface Props {
  filters: InsightsFilters | null
  query: InsightsQuery
  onChange: (next: InsightsQuery) => void
  disabled?: boolean
}

const CUSTOM = "custom"

function isoDay(d: Date): string {
  return d.toISOString().slice(0, 10)
}

export function FilterBar({ filters, query, onChange, disabled }: Props) {
  const presets = filters?.days?.length ? filters.days : DAY_PRESETS
  const maxRange = filters?.max_range_days ?? DEFAULT_MAX_RANGE_DAYS
  const isCustom = !!(query.dateFrom && query.dateTo)
  const [customOpen, setCustomOpen] = useState(isCustom)
  const [from, setFrom] = useState(query.dateFrom ?? "")
  const [to, setTo] = useState(query.dateTo ?? "")
  const [rangeError, setRangeError] = useState<string | null>(null)

  // Keep the drafts in step with the URL (back/forward, shared links).
  useEffect(() => {
    setFrom(query.dateFrom ?? "")
    setTo(query.dateTo ?? "")
    if (query.dateFrom && query.dateTo) setCustomOpen(true)
  }, [query.dateFrom, query.dateTo])

  const applyRange = (f: string, t: string) => {
    if (!f || !t) { setRangeError(null); return } // wait until both are filled in
    const err = validateRange(f, t, maxRange)
    setRangeError(err)
    if (!err) onChange({ ...query, dateFrom: f, dateTo: t })
  }

  const onPreset = (v: string) => {
    if (v === CUSTOM) {
      setCustomOpen(true)
      const end = isoDay(new Date())
      const start = isoDay(new Date(Date.now() - 29 * 86400000))
      setFrom(start); setTo(end)
      applyRange(start, end)
      return
    }
    setCustomOpen(false)
    setRangeError(null)
    onChange({ ...query, days: Number(v), dateFrom: null, dateTo: null })
  }

  const languages = Array.from(new Set([...(filters?.languages ?? []), ...(query.language !== "all" ? [query.language] : [])]))
  const timezones = filters?.timezones?.length
    ? filters.timezones
    : [{ id: DEFAULT_TZ, label: "India (IST)" }]
  const tzOptions = timezones.some((t) => t.id === query.tz) ? timezones : [...timezones, { id: query.tz, label: query.tz }]
  const companies = filters?.companies ?? []
  const companyOptions =
    query.companyId === "all" || companies.some((c) => c.company_id === query.companyId)
      ? companies
      : [...companies, { company_id: query.companyId, name: null }]

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-end gap-3">
        <div className="space-y-1.5 w-full sm:w-52">
          <Label htmlFor="f-company" className="text-xs text-slate-500">Company</Label>
          <Select value={query.companyId} onValueChange={(v) => onChange({ ...query, companyId: v })} disabled={disabled}>
            <SelectTrigger id="f-company" aria-label="Company"><SelectValue placeholder="All companies" /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All companies</SelectItem>
              {companyOptions.map((c) => (
                <SelectItem key={c.company_id} value={c.company_id}>{c.name || c.company_id}</SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5 w-full sm:w-44">
          <Label htmlFor="f-range" className="text-xs text-slate-500">Time period</Label>
          <Select value={customOpen || isCustom ? CUSTOM : String(query.days)} onValueChange={onPreset} disabled={disabled}>
            <SelectTrigger id="f-range" aria-label="Time period"><SelectValue /></SelectTrigger>
            <SelectContent>
              {presets.map((d) => <SelectItem key={d} value={String(d)}>Last {d} days</SelectItem>)}
              <SelectItem value={CUSTOM}>Choose dates</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5 w-full sm:w-56">
          <Label htmlFor="f-platform" className="text-xs text-slate-500">Where it was played</Label>
          <Select value={query.surface} onValueChange={(v) => onChange({ ...query, surface: v as InsightsQuery["surface"] })} disabled={disabled}>
            <SelectTrigger id="f-platform" aria-label="Where it was played"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Mobile app and website</SelectItem>
              <SelectItem value="mobile">Mobile app only</SelectItem>
              <SelectItem value="web">Website only</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5 w-full sm:w-44">
          <Label htmlFor="f-language" className="text-xs text-slate-500">Language</Label>
          <Select value={query.language} onValueChange={(v) => onChange({ ...query, language: v })} disabled={disabled}>
            <SelectTrigger id="f-language" aria-label="Language"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">All languages</SelectItem>
              {languages.map((l) => <SelectItem key={l} value={l}>{languageLabel(l)}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>

        <div className="space-y-1.5 w-full sm:w-44">
          <Label htmlFor="f-tz" className="text-xs text-slate-500">Time zone</Label>
          <Select value={query.tz} onValueChange={(v) => onChange({ ...query, tz: v })} disabled={disabled}>
            <SelectTrigger id="f-tz" aria-label="Time zone"><SelectValue /></SelectTrigger>
            <SelectContent>
              {tzOptions.map((t) => <SelectItem key={t.id} value={t.id}>{t.label}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
      </div>

      {customOpen && (
        <div className="flex flex-wrap items-end gap-3">
          <div className="space-y-1.5">
            <Label htmlFor="f-from" className="text-xs text-slate-500">From</Label>
            <Input id="f-from" type="date" value={from} max={to || undefined} disabled={disabled}
              onChange={(e) => { setFrom(e.target.value); applyRange(e.target.value, to) }} className="w-44" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="f-to" className="text-xs text-slate-500">To</Label>
            <Input id="f-to" type="date" value={to} min={from || undefined} disabled={disabled}
              onChange={(e) => { setTo(e.target.value); applyRange(from, e.target.value) }} className="w-44" />
          </div>
          <p className={`text-xs ${rangeError ? "text-red-600" : "text-slate-500"}`} role={rangeError ? "alert" : undefined}>
            {rangeError ?? `Both dates are included. Up to ${maxRange} days.`}
          </p>
        </div>
      )}

      <div className="flex items-center gap-2">
        <Switch id="f-internal" checked={query.excludeInternal} disabled={disabled}
          onCheckedChange={(v) => onChange({ ...query, excludeInternal: v })} />
        <Label htmlFor="f-internal" className="text-sm text-slate-700">Leave out our own team's accounts (@workfloww.ai)</Label>
      </div>
    </div>
  )
}
