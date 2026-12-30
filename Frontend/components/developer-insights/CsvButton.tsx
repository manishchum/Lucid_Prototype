"use client"

import { Download } from "lucide-react"
import { Button } from "@/components/ui/button"
import { downloadCsv } from "@/lib/insights-csv"

export function CsvButton({
  section, headers, rows, disabled,
}: { section: string; headers: string[]; rows: unknown[][]; disabled?: boolean }) {
  return (
    <Button size="sm" variant="outline" disabled={disabled || rows.length === 0}
      onClick={() => downloadCsv(section, headers, rows)} aria-label={`Export ${section} as CSV`}>
      <Download className="mr-2 h-4 w-4" />
      CSV
    </Button>
  )
}
