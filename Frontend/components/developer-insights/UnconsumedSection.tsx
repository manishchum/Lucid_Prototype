"use client"

import { useState } from "react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount } from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL } from "@/lib/insights-terms"
import { Labelled } from "./InfoHint"
import type { UnconsumedRow } from "./types"

const PAGE = 15

export function UnconsumedSection({ rows }: { rows: UnconsumedRow[] }) {
  const [showAll, setShowAll] = useState(false)
  const shown = showAll ? rows : rows.slice(0, PAGE)
  return (
    <section className="space-y-3" aria-labelledby="unconsumed-heading">
      <div>
        <h2 id="unconsumed-heading" className="text-lg font-semibold text-slate-900">Not played yet</h2>
        <p className="text-sm text-slate-500">
          Modules that have a podcast or video, but nobody played it in this time period. "Opened by" shows how many learners opened the module anyway: a high number means people saw the module but skipped the podcast or video.
        </p>
      </div>
      <Card className="border-slate-200">
        <CardContent className="p-0">
          {rows.length === 0 ? (
            <p className="p-6 text-sm text-slate-500">Every module with a podcast or video was played at least once in this time period.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="min-w-[220px]">Module</TableHead>
                  <TableHead>Available as</TableHead>
                  <TableHead><Labelled label={TERMS.openedBy.label} hint={TERMS.openedBy.hint} /></TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {shown.map((r) => (
                  <TableRow key={r.processed_module_id}>
                    <TableCell className="font-medium text-slate-900">{r.module_title || "Untitled module"}</TableCell>
                    <TableCell>
                      <span className="flex gap-1.5">
                        {r.has_podcast && <Badge variant="secondary">{PODCAST_LABEL}</Badge>}
                        {r.has_video && <Badge variant="secondary">{VIDEO_LABEL}</Badge>}
                        {!r.has_podcast && !r.has_video && <span className="text-slate-300">–</span>}
                      </span>
                    </TableCell>
                    <TableCell className="tabular-nums">{formatCount(r.openers)}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
      {rows.length > PAGE && (
        <Button variant="ghost" size="sm" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${rows.length} modules`}
        </Button>
      )}
    </section>
  )
}
