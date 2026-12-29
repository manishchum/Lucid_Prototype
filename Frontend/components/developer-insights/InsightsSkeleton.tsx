import { Skeleton } from "@/components/ui/skeleton"

/** Card shell with a title and description placeholder. */
function PanelShell({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return (
    <div className={`min-w-0 rounded-2xl border border-slate-200 bg-white p-5 ${className}`}>
      <div className="mb-4 space-y-2">
        <Skeleton className="h-4 w-48" />
        <Skeleton className="h-3 w-72 max-w-full" />
      </div>
      {children}
    </div>
  )
}

function Lines({ rows }: { rows: number }) {
  return (
    <div className="space-y-3">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-4 w-full" />)}
    </div>
  )
}

/** Placeholder shaped like the loaded page, card by card. */
export function InsightsSkeleton() {
  return (
    <div className="space-y-4" role="status" aria-busy="true" aria-label="Loading insights">
      <div className="grid gap-4 lg:grid-cols-2">
        <PanelShell><Lines rows={8} /></PanelShell>
        <PanelShell><Skeleton className="h-64 w-full rounded-lg" /></PanelShell>
      </div>
      <PanelShell><Lines rows={7} /></PanelShell>
      <div className="grid gap-4 lg:grid-cols-2">
        <PanelShell>
          <div className="grid grid-cols-[40px_repeat(24,minmax(0,1fr))] gap-[2px]">
            {Array.from({ length: 7 * 25 }, (_, i) => <Skeleton key={i} className="h-5 rounded-[3px]" />)}
          </div>
        </PanelShell>
        <PanelShell><Lines rows={6} /></PanelShell>
      </div>
      <PanelShell><Lines rows={5} /></PanelShell>
      <div className="grid gap-4 lg:grid-cols-2">
        <PanelShell><Lines rows={4} /></PanelShell>
        <PanelShell><Lines rows={5} /></PanelShell>
      </div>
      <span className="sr-only">Loading insights…</span>
    </div>
  )
}
