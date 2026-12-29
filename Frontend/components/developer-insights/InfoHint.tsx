"use client"

import { Info } from "lucide-react"
import { Tooltip, TooltipContent, TooltipProvider, TooltipTrigger } from "@/components/ui/tooltip"

/** A small (i) that explains a label in plain words. Works with mouse, keyboard and screen readers. */
export function InfoHint({ text, className = "" }: { text: string; className?: string }) {
  return (
    <TooltipProvider delayDuration={100}>
      <Tooltip>
        <TooltipTrigger asChild>
          <button
            type="button"
            aria-label={text}
            className={`inline-flex align-middle text-slate-400 hover:text-slate-600 focus-visible:outline focus-visible:outline-2 focus-visible:outline-indigo-500 ${className}`}
          >
            <Info className="h-3.5 w-3.5" aria-hidden="true" />
          </button>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs text-xs font-normal leading-relaxed">{text}</TooltipContent>
      </Tooltip>
    </TooltipProvider>
  )
}

/** A label followed by its (i) hint. */
export function Labelled({ label, hint }: { label: string; hint?: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      {label}
      {hint ? <InfoHint text={hint} /> : null}
    </span>
  )
}
