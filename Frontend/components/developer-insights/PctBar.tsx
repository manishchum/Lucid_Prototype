import { formatPct } from "@/lib/insights-format"

export function PctBar({ value, color, label }: { value: number | null; color: string; label: string }) {
  return (
    <div className="flex items-center gap-2">
      <div className="h-2 w-24 overflow-hidden rounded-full bg-slate-100" role="img"
        aria-label={`Average ${formatPct(value, 0)} ${label}`}>
        <div className="h-full rounded-full" style={{ width: `${Math.min(100, Math.max(0, value ?? 0))}%`, background: color }} />
      </div>
      <span className="tabular-nums text-sm">{formatPct(value, 0)}</span>
    </div>
  )
}
