"use client"

import { useMemo } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount, formatDuration, formatPct } from "@/lib/insights-format"
import { CsvButton } from "./CsvButton"
import { FORMAT_COLORS, type LanguageRow } from "./types"

export function LanguageSection({ rows }: { rows: LanguageRow[] }) {
  const sorted = useMemo(
    () => [...rows].sort((a, b) => a.language.localeCompare(b.language) || a.content_type.localeCompare(b.content_type)),
    [rows],
  )
  const chart = useMemo(() => {
    const m = new Map<string, { language: string; podcast: number; video: number }>()
    for (const r of rows) {
      const e = m.get(r.language) ?? { language: r.language, podcast: 0, video: 0 }
      e[r.content_type] += r.sessions
      m.set(r.language, e)
    }
    return [...m.values()].sort((a, b) => b.podcast + b.video - (a.podcast + a.video))
  }, [rows])

  return (
    <section className="space-y-3" aria-labelledby="language-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="language-heading" className="text-lg font-semibold text-slate-900">Language</h2>
          <p className="text-sm text-slate-500">Sessions and depth by the language that was played, per format.</p>
        </div>
        <CsvButton section="language" headers={["Language", "Format", "Learners", "Sessions", "Total time (s)", "Avg % watched"]}
          rows={sorted.map((r) => [r.language, r.content_type, r.learners, r.sessions, r.total_seconds, r.avg_watched_pct])} />
      </div>

      {rows.length === 0 ? (
        <Card className="border-slate-200">
          <CardContent className="p-6 text-sm text-slate-500">No language data in this range.</CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
          <Card className="border-slate-200">
            <CardContent className="p-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Language</TableHead>
                    <TableHead>Format</TableHead>
                    <TableHead>Learners</TableHead>
                    <TableHead>Sessions</TableHead>
                    <TableHead>Time</TableHead>
                    <TableHead>Avg % watched</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {sorted.map((r) => (
                    <TableRow key={`${r.language}-${r.content_type}`}>
                      <TableCell className="font-medium text-slate-900">{r.language}</TableCell>
                      <TableCell>
                        <span className="inline-flex items-center gap-1.5 text-sm">
                          <span className="h-2 w-2 rounded-full" style={{ background: FORMAT_COLORS[r.content_type] }} />
                          {r.content_type === "podcast" ? "Podcast" : "Video"}
                        </span>
                      </TableCell>
                      <TableCell className="tabular-nums">{formatCount(r.learners)}</TableCell>
                      <TableCell className="tabular-nums">{formatCount(r.sessions)}</TableCell>
                      <TableCell className="tabular-nums">{formatDuration(r.total_seconds)}</TableCell>
                      <TableCell className="tabular-nums">{formatPct(r.avg_watched_pct, 0)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
          <Card className="border-slate-200">
            <CardContent className="h-64 p-4" role="img" aria-label="Sessions by language and format">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chart} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="language" tickLine={false} />
                  <YAxis allowDecimals={false} tickLine={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="podcast" name="Podcast" fill={FORMAT_COLORS.podcast} radius={[4, 4, 0, 0]} />
                  <Bar dataKey="video" name="Video" fill={FORMAT_COLORS.video} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </div>
      )}
    </section>
  )
}
