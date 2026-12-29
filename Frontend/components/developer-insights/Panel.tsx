"use client"

import { Button } from "@/components/ui/button"

/** A titled card: the building block of the workbench layout. */
export function Panel({
  id, title, description, actions, children, className = "",
}: { id: string; title: string; description?: string; actions?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <section aria-labelledby={id} className={`min-w-0 rounded-2xl border border-slate-200 bg-white p-5 ${className}`}>
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div className="space-y-1">
          <h2 id={id} className="text-base font-semibold text-slate-900">{title}</h2>
          {description ? <p className="text-xs leading-relaxed text-slate-500">{description}</p> : null}
        </div>
        {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
      </div>
      {children}
    </section>
  )
}

/** Small round toggle buttons (one selected at a time). */
export function Pills<T extends string>({
  label, value, options, onChange,
}: { label: string; value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={label}>
      {options.map(([v, text]) => (
        <Button key={v} type="button" size="sm" variant={value === v ? "default" : "outline"} aria-pressed={value === v}
          className="h-8 rounded-full px-3 text-[13px] font-medium" onClick={() => onChange(v)}>
          {text}
        </Button>
      ))}
    </div>
  )
}

/** Shared look of the compact tables. */
export const TABLE_WRAP = "overflow-x-auto rounded-xl border border-slate-200"
export const TH = "whitespace-nowrap bg-slate-50 px-3 py-2.5 text-left text-xs font-medium text-slate-500"
export const TD = "px-3 py-2.5 align-middle text-[13px] tabular-nums text-slate-900"
