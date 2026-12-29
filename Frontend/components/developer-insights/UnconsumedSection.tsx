"use client"

import { useState } from "react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { formatCount } from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL } from "@/lib/insights-terms"
import { Labelled } from "./InfoHint"
import { Panel, TABLE_WRAP, TD, TH } from "./Panel"
import type { UnconsumedRow } from "./types"

const PAGE = 6

export function UnconsumedSection({ rows }: { rows: UnconsumedRow[] }) {
  const [showAll, setShowAll] = useState(false)
  const shown = showAll ? rows : rows.slice(0, PAGE)
  return (
    <Panel id="unconsumed-heading" title="Not played yet"
      description={'Modules that have a podcast or video, but nobody played it in this time period. A high "Opened by" means people saw the module but skipped the podcast or video.'}>
      {rows.length === 0 ? (
        <p className="py-2 text-sm text-slate-500">Every module with a podcast or video was played at least once in this period.</p>
      ) : (
        <div className={TABLE_WRAP}>
          <table className="w-full">
            <thead>
              <tr>
                <th scope="col" className={`${TH} min-w-[180px]`}>Module</th>
                <th scope="col" className={TH}>Available as</th>
                <th scope="col" className={TH}><Labelled label={TERMS.openedBy.label} hint={TERMS.openedBy.hint} /></th>
              </tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.processed_module_id} className="border-t border-slate-100">
                  <th scope="row" className={`${TD} text-left font-medium`}>{r.module_title || "Untitled module"}</th>
                  <td className={TD}>
                    <span className="flex flex-wrap gap-1.5">
                      {r.has_podcast && <Badge variant="secondary">{PODCAST_LABEL}</Badge>}
                      {r.has_video && <Badge variant="secondary">{VIDEO_LABEL}</Badge>}
                      {!r.has_podcast && !r.has_video && <span className="text-slate-300">–</span>}
                    </span>
                  </td>
                  <td className={TD}>{formatCount(r.openers)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows.length > PAGE && (
        <Button variant="ghost" size="sm" className="mt-3" onClick={() => setShowAll((v) => !v)}>
          {showAll ? "Show fewer" : `Show all ${rows.length} modules`}
        </Button>
      )}
    </Panel>
  )
}
