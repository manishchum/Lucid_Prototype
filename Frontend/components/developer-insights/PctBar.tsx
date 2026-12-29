import { formatPct } from "@/lib/insights-format"

export function PctBar({ value, color, label }: { value: number | null; color: string; label: string }) {
  return (
    <div className="flex items-center gap-2">
      <div className="h-1.5 w-20 shrink-0 overflow-hidden rounded-full bg-slate-100" role="img"
        aria-label={`Average ${formatPct(value, 0)} ${label}`}>
        <div className="h-full rounded-full" style={{ width: `${Math.min(100, Math.max(0, value ?? 0))}%`, background: color }} />
      </div>
      <span className="w-9 tabular-nums text-[13px]">{formatPct(value, 0)}</span>
    </div>
  )
}
