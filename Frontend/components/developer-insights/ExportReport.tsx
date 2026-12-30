"use client"

import { useMemo, useState } from "react"
import { AlertTriangle, CheckCircle2, FileText, Loader2 } from "lucide-react"
import { Alert, AlertDescription } from "@/components/ui/alert"
import { Button } from "@/components/ui/button"
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger,
} from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { LIMITS, buildReportModel } from "@/lib/insights-report/model"
import type { ContentInsights, InsightsFilters, InsightsQuery } from "./types"

interface Props {
  data: ContentInsights | null
  query: InsightsQuery
  filters: InsightsFilters | null
  /** True while loading, on error, or when nothing was played (there is nothing to report). */
  disabled?: boolean
}

const CONTENTS = [
  "The headline numbers and a few plain-English highlights",
  "Podcast vs explainer video, side by side, with a chart",
  "Plays over time, the busiest times, and languages",
  "Every module that was played, with how much of it was played",
  "Quiz results, modules nobody played, and a guide to every number",
]

/** "Download report" button and the small options dialog in front of it. */
export function ExportReport({ data, query, filters, disabled }: Props) {
  const [open, setOpen] = useState(false)
  const [preparedFor, setPreparedFor] = useState("")
  const [showNames, setShowNames] = useState(true)
  const [includeAll, setIncludeAll] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [done, setDone] = useState<string | null>(null)

  const onOpenChange = (next: boolean) => {
    setOpen(next)
    if (next) {
      // A report that covers every company should not name modules unless you choose to.
      setShowNames(query.companyId !== "all")
      setError(null)
      setDone(null)
    }
  }

  const model = useMemo(
    () => (open && data ? buildReportModel(data, query, filters, { preparedFor, showModuleNames: showNames, includeAllModules: includeAll }) : null),
    [open, data, query, filters, preparedFor, showNames, includeAll],
  )

  const download = async () => {
    if (!model) return
    setBusy(true)
    setError(null)
    try {
      const { downloadReport } = await import("@/lib/insights-report/generate") // loaded only when needed
      setDone(downloadReport(model))
    } catch {
      setError("We couldn't create the report. Please try again.")
    } finally {
      setBusy(false)
    }
  }

  const scope = model?.scope.filter((s) => ["Time period", "Company", "Where it was played", "Language"].includes(s.label))

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogTrigger asChild>
        <Button variant="outline" size="sm" disabled={disabled || !data}>
          <FileText className="mr-2 h-4 w-4" />
          Download report
        </Button>
      </DialogTrigger>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>Download report (PDF)</DialogTitle>
          <DialogDescription>
            A short report you can share. It uses the filters you have picked on this page.
          </DialogDescription>
        </DialogHeader>

        {model && (
          <div className="space-y-4 text-sm">
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 rounded-lg bg-slate-50 p-3 text-[13px]">
              {scope?.map((s) => (
                <div key={s.label} className="contents">
                  <dt className="text-slate-500">{s.label}</dt>
                  <dd className="text-slate-900">{s.value}</dd>
                </div>
              ))}
            </dl>

            <div className="space-y-1.5">
              <Label htmlFor="report-prepared" className="text-xs text-slate-600">Prepared for (optional)</Label>
              <Input id="report-prepared" value={preparedFor} maxLength={80} placeholder="For example: Acme Ventures"
                onChange={(e) => setPreparedFor(e.target.value)} />
            </div>

            <div className="flex items-start gap-3">
              <Switch id="report-names" checked={showNames} onCheckedChange={setShowNames} className="mt-0.5" />
              <div className="space-y-0.5">
                <Label htmlFor="report-names" className="text-[13px] text-slate-900">Show module names</Label>
                <p className="text-xs text-slate-500">Turn this off to show &ldquo;Module 1, Module 2 &hellip;&rdquo; instead of real names.</p>
              </div>
            </div>

            <div className="flex items-start gap-3">
              <Switch id="report-all" checked={includeAll} onCheckedChange={setIncludeAll} className="mt-0.5" />
              <div className="space-y-0.5">
                <Label htmlFor="report-all" className="text-[13px] text-slate-900">Include every module (longer report)</Label>
                <p className="text-xs text-slate-500">By default the {LIMITS.modules} most played lines are listed.</p>
              </div>
            </div>

            <div>
              <div className="mb-1.5 text-xs font-medium text-slate-600">What is inside</div>
              <ul className="list-disc space-y-0.5 pl-5 text-[13px] text-slate-700">
                {CONTENTS.map((c) => <li key={c}>{c}</li>)}
              </ul>
            </div>

            {model.warnings.map((w) => (
              <Alert key={w} className="border-amber-300 bg-amber-50 text-amber-900">
                <AlertTriangle className="h-4 w-4 !text-amber-700" />
                <AlertDescription className="text-[13px]">{w}</AlertDescription>
              </Alert>
            ))}
            {error && (
              <Alert variant="destructive"><AlertDescription className="text-[13px]">{error}</AlertDescription></Alert>
            )}
            {done && (
              <Alert className="border-emerald-300 bg-emerald-50 text-emerald-900">
                <CheckCircle2 className="h-4 w-4 !text-emerald-700" />
                <AlertDescription className="text-[13px]">Downloaded {done}</AlertDescription>
              </Alert>
            )}
          </div>
        )}

        <DialogFooter className="gap-2 sm:gap-2">
          <Button variant="ghost" onClick={() => setOpen(false)}>{done ? "Close" : "Cancel"}</Button>
          <Button onClick={download} disabled={busy || !model}>
            {busy ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : <FileText className="mr-2 h-4 w-4" />}
            {done ? "Download again" : "Download PDF"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
