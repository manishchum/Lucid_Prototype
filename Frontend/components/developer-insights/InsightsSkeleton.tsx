import { Card, CardContent } from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"

/** Section title + one-line description placeholder. */
function SectionHead() {
  return (
    <div className="space-y-2">
      <Skeleton className="h-5 w-56" />
      <Skeleton className="h-3.5 w-80 max-w-full" />
    </div>
  )
}

function StatCard() {
  return (
    <Card className="border-slate-200">
      <CardContent className="space-y-4 p-5">
        <Skeleton className="h-4 w-24" />
        <div className="grid grid-cols-2 gap-4">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="space-y-2">
              <Skeleton className="h-3 w-16" />
              <Skeleton className="h-6 w-20" />
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

function TableRows({ rows }: { rows: number }) {
  return (
    <Card className="border-slate-200">
      <CardContent className="space-y-3 p-5">
        <div className="flex gap-3">
          <Skeleton className="h-8 w-32" />
          <Skeleton className="h-8 w-32" />
        </div>
        {Array.from({ length: rows }, (_, i) => (
          <div key={i} className="grid grid-cols-[2fr_1fr_1fr_1fr] items-center gap-4">
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function HeatmapGrid() {
  return (
    <Card className="border-slate-200">
      <CardContent className="space-y-1.5 p-5">
        {Array.from({ length: 7 }, (_, r) => (
          <div key={r} className="flex items-center gap-1.5">
            <Skeleton className="h-4 w-8 shrink-0" />
            <div className="grid flex-1 gap-1.5" style={{ gridTemplateColumns: "repeat(24, minmax(0, 1fr))" }}>
              {Array.from({ length: 24 }, (_, c) => <Skeleton key={c} className="h-6 rounded-sm" />)}
            </div>
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

/** Placeholder shaped like the loaded page, section by section. */
export function InsightsSkeleton() {
  return (
    <div className="space-y-8" role="status" aria-busy="true" aria-label="Loading insights">
      {/* Podcast vs video summary */}
      <section className="space-y-3">
        <SectionHead />
        <div className="grid gap-4 md:grid-cols-3">
          <StatCard />
          <StatCard />
          <StatCard />
        </div>
      </section>

      {/* Reach / depth charts */}
      <section className="grid gap-4 md:grid-cols-2">
        {[0, 1].map((i) => (
          <Card key={i} className="border-slate-200">
            <CardContent className="space-y-3 p-5">
              <Skeleton className="h-4 w-28" />
              <Skeleton className="h-44 w-full rounded-lg" />
            </CardContent>
          </Card>
        ))}
      </section>

      {/* Most / least consumed */}
      <section className="space-y-3">
        <SectionHead />
        <TableRows rows={6} />
      </section>

      {/* Duration and drop-off */}
      <section className="space-y-3">
        <SectionHead />
        <TableRows rows={5} />
      </section>

      {/* Peak times */}
      <section className="space-y-3">
        <SectionHead />
        <HeatmapGrid />
      </section>

      {/* Format and quiz outcome */}
      <section className="space-y-3">
        <SectionHead />
        <TableRows rows={5} />
      </section>

      <span className="sr-only">Loading insights…</span>
    </div>
  )
}
