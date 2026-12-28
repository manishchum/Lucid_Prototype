"use client"

import { Label } from "@/components/ui/label"
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import type { InsightsFilters, InsightsQuery } from "./types"

interface Props {
  filters: InsightsFilters | null
  query: InsightsQuery
  onChange: (next: InsightsQuery) => void
  disabled?: boolean
}

export function FilterBar({ filters, query, onChange, disabled }: Props) {
  const days = filters?.days?.length ? filters.days : [7, 30, 90]
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <div className="space-y-1.5">
        <Label className="text-xs text-slate-500">Company</Label>
        <Select value={query.companyId} onValueChange={(v) => onChange({ ...query, companyId: v })} disabled={disabled}>
          <SelectTrigger aria-label="Company">
            <SelectValue placeholder="All companies" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">All companies</SelectItem>
            {(filters?.companies ?? []).map((c) => (
              <SelectItem key={c.company_id} value={c.company_id}>
                {c.name || c.company_id}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="space-y-1.5">
        <Label className="text-xs text-slate-500">Date range</Label>
        <Select value={String(query.days)} onValueChange={(v) => onChange({ ...query, days: Number(v) })} disabled={disabled}>
          <SelectTrigger aria-label="Date range">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {days.map((d) => (
              <SelectItem key={d} value={String(d)}>
                Last {d} days
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      <div className="space-y-1.5">
        <Label className="text-xs text-slate-500">Where it was played</Label>
        <Select
          value={query.surface}
          onValueChange={(v) => onChange({ ...query, surface: v as InsightsQuery["surface"] })}
          disabled={disabled}
        >
          <SelectTrigger aria-label="Surface">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all">Mobile and web</SelectItem>
            <SelectItem value="mobile">Mobile app only</SelectItem>
            <SelectItem value="web">Web only</SelectItem>
          </SelectContent>
        </Select>
      </div>
    </div>
  )
}
