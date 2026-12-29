"use client"

import { useMemo } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"
import { Card, CardContent } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { formatCount, formatDuration, formatPct, languageLabel } from "@/lib/insights-format"
import { PODCAST_LABEL, TERMS, VIDEO_LABEL, typeLabel } from "@/lib/insights-terms"
import { CsvButton } from "./CsvButton"
import { Labelled } from "./InfoHint"
import { FORMAT_COLORS, type LanguageRow } from "./types"

export function LanguageSection({ rows }: { rows: LanguageRow[] }) {
  const sorted = useMemo(
    () => [...rows].sort((a, b) => a.language.localeCompare(b.language) || a.content_type.localeCompare(b.content_type)),
    [rows],
  )
  const chart = useMemo(() => {
    const m = new Map<string, { language: string; podcast: number; video: number }>()
    for (const r of rows) {
      const e = m.get(r.language) ?? { language: languageLabel(r.language), podcast: 0, video: 0 }
      e[r.content_type] += r.sessions
      m.set(r.language, e)
    }
    return [...m.values()].sort((a, b) => b.podcast + b.video - (a.podcast + a.video))
  }, [rows])

  return (
    <section className="space-y-3" aria-labelledby="language-heading">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 id="language-heading" className="text-lg font-semibold text-slate-900">Languages</h2>
          <p className="text-sm text-slate-500">Which languages people play podcasts and videos in, and how much of it they play.</p>
        </div>
        <CsvButton section="language" headers={["Language", "Type", "Learners", "Plays", "Total time (seconds)", "Actually played (%)"]}
          rows={sorted.map((r) => [languageLabel(r.language), typeLabel(r.content_type), r.learners, r.sessions, r.total_seconds, r.avg_watched_pct])} />
      </div>

      {rows.length === 0 ? (
        <Card className="border-slate-200">
          <CardContent className="p-6 text-sm text-slate-500">Nothing was played in this time period.</CardContent>
        </Card>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[2fr_1fr]">
          <Card className="border-slate-200">
            <CardContent className="p-0">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Language</TableHead>
                    <TableHead>Type</TableHead>
                    <TableHead><Labelled label={TERMS.learners.label} hint={TERMS.learners.hint} /></TableHead>
                    <TableHead><Labelled label={TERMS.plays.label} hint={TERMS.plays.hint} /></TableHead>
                    <TableHead><Labelled label="Time" hint={TERMS.totalTime.hint} /></TableHead>
                    <TableHead><Labelled label={TERMS.actuallyPlayed.label} hint={TERMS.actuallyPlayed.hint} /></TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {sorted.map((r) => (
                    <TableRow key={`${r.language}-${r.content_type}`}>
                      <TableCell className="font-medium text-slate-900">{languageLabel(r.language)}</TableCell>
                      <TableCell>
                        <span className="inline-flex items-center gap-1.5 text-sm">
                          <span className="h-2 w-2 rounded-full" style={{ background: FORMAT_COLORS[r.content_type] }} />
                          {typeLabel(r.content_type)}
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
            <CardContent className="h-64 p-4" role="img" aria-label="Plays by language, podcast and explainer video">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chart} margin={{ top: 8, right: 8, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" vertical={false} />
                  <XAxis dataKey="language" tickLine={false} />
                  <YAxis allowDecimals={false} tickLine={false} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="podcast" name={PODCAST_LABEL} fill={FORMAT_COLORS.podcast} radius={[4, 4, 0, 0]} />
                  <Bar dataKey="video" name={VIDEO_LABEL} fill={FORMAT_COLORS.video} radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </CardContent>
          </Card>
        </div>
      )}
    </section>
  )
}
