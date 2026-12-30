/** CSV helpers for the insights page. Pure, except downloadCsv which needs a browser. */

/** Escape one cell: neutralise formula injection, then quote when needed. */
export function csvCell(value: unknown): string {
  if (value === null || value === undefined) return ""
  let s = typeof value === "number" ? (Number.isFinite(value) ? String(value) : "") : String(value)
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`
  if (/[",\r\n]/.test(s)) s = `"${s.replace(/"/g, '""')}"`
  return s
}

export function toCsv(headers: string[], rows: unknown[][]): string {
  const lines = [headers, ...rows].map((r) => r.map(csvCell).join(","))
  return lines.join("\r\n") + "\r\n"
}

export const CSV_BOM = "\uFEFF"

export function csvFilename(section: string, date: Date = new Date()): string {
  const safe = section.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "export"
  return `insights-${safe}-${date.toISOString().slice(0, 10)}.csv`
}

export function downloadCsv(section: string, headers: string[], rows: unknown[][]): void {
  if (typeof document === "undefined") return
  const blob = new Blob([CSV_BOM + toCsv(headers, rows)], { type: "text/csv;charset=utf-8" })
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = csvFilename(section)
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
