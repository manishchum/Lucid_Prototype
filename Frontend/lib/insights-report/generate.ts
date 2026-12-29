/**
 * Draws the content insights report as a PDF (A4, portrait) with jsPDF + autoTable.
 * Charts are drawn as vector shapes, so text stays selectable and sharp at any zoom.
 * All wording and numbers come from the report model (model.ts).
 */
import jsPDF from "jspdf"
import autoTable from "jspdf-autotable"
import { pdfSafe, slug } from "./pdf-text"
import type { ReportModel } from "./model"

type RGB = [number, number, number]

const PAGE_W = 210
const PAGE_H = 297
const M = 14
const CW = PAGE_W - M * 2
const FOOTER_Y = PAGE_H - 8
const BOTTOM = PAGE_H - 16

const IND: RGB = [79, 70, 229]
const AMB: RGB = [217, 119, 6]
const INK: RGB = [17, 24, 39]
const MUTED: RGB = [91, 100, 114]
const LINE: RGB = [226, 229, 235]
const SOFT: RGB = [248, 250, 252]
const GREY_BAR: RGB = [148, 163, 184]
const AMB_TXT: RGB = [180, 83, 9]
const BRAND: RGB = [109, 40, 217] // #6d28d9, the logo's purple
const BRAND_LIGHT: RGB = [203, 219, 245] // #cbdbf5, the logo's light square

/** The Lucid mark (public/logo.svg), as polygons in its own 768 x 1024 box. Exported for tests. */
export const LOGO = {
  width: 768,
  height: 1024,
  purple: [
    [[256, 0], [768, 0], [768, 512], [512, 512], [512, 256], [256, 256]],
    [[0, 256], [0, 768], [512, 768], [512, 512], [256, 512], [256, 256]],
  ] as [number, number][][],
  light: [[[512, 768], [768, 768], [768, 1024], [512, 1024]]] as [number, number][][],
}

/** A colour at some strength over white (jsPDF has no easy per-shape opacity). */
const tint = (c: RGB, a: number): RGB => [
  Math.round(255 - (255 - c[0]) * a),
  Math.round(255 - (255 - c[1]) * a),
  Math.round(255 - (255 - c[2]) * a),
]

const fmtNum = (n: number) => n.toLocaleString("en-IN")

/** Smallest "nice" axis maximum and step so there are at most `maxTicks` gridlines. Exported for tests. */
export function niceScale(max: number, maxTicks = 5): { max: number; step: number } {
  if (!Number.isFinite(max) || max <= 0) return { max: 1, step: 1 }
  const raw = max / maxTicks
  const pow = Math.pow(10, Math.floor(Math.log10(raw)))
  const step = [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw) ?? raw
  return { step, max: Math.ceil(max / step) * step }
}

/** Indexes of at most `count` evenly spaced labels, always including the first and last. Exported for tests. */
export function labelIndexes(n: number, count: number): number[] {
  if (n <= 0) return []
  if (n <= count) return Array.from({ length: n }, (_, i) => i)
  const out = new Set<number>()
  for (let i = 0; i < count; i++) out.add(Math.round((i * (n - 1)) / (count - 1)))
  return [...out]
}

export function buildReportPdf(model: ReportModel): jsPDF {
  const doc = new jsPDF({ orientation: "portrait", unit: "mm", format: "a4", compress: true })
  doc.setProperties({
    title: pdfSafe(`${model.title} - ${model.period}`).replace(/[\u2013\u2014]/g, "-"),
    subject: "Podcast and explainer video engagement",
    author: "Lucid",
    creator: "Lucid content insights",
  })
  let y = 0
  const headerDone = new Set<number>()

  const setText = (c: RGB) => doc.setTextColor(c[0], c[1], c[2])
  const setFill = (c: RGB) => doc.setFillColor(c[0], c[1], c[2])
  const setDraw = (c: RGB) => doc.setDrawColor(c[0], c[1], c[2])
  /** Draws the Lucid mark with its top-left at (x, y), `h` mm tall. Returns its width. */
  const logo = (x: number, y: number, h: number): number => {
    const k = h / LOGO.height
    const polygon = (pts: [number, number][], c: RGB) => {
      setFill(c)
      const rel = pts.slice(1).map((pt, i) => [(pt[0] - pts[i][0]) * k, (pt[1] - pts[i][1]) * k])
      doc.lines(rel, x + pts[0][0] * k, y + pts[0][1] * k, [1, 1], "F", true)
    }
    LOGO.purple.forEach((pts) => polygon(pts, BRAND))
    LOGO.light.forEach((pts) => polygon(pts, BRAND_LIGHT))
    return LOGO.width * k
  }
  const font = (size: number, style: "normal" | "bold" = "normal", color: RGB = INK) => {
    doc.setFont("helvetica", style)
    doc.setFontSize(size)
    setText(color)
  }
  const text = (s: string, x: number, yy: number, opt?: Parameters<jsPDF["text"]>[3]) => doc.text(pdfSafe(s), x, yy, opt)
  const wrap = (s: string, width: number): string[] => doc.splitTextToSize(pdfSafe(s), width) as string[]

  // ---------- page furniture ----------
  const runningHeader = () => {
    const no = doc.getCurrentPageInfo().pageNumber
    if (no === 1 || headerDone.has(no)) return
    headerDone.add(no)
    const lw = logo(M, 5.2, 5.6)
    font(7.5, "normal", MUTED)
    text(model.title, M + lw + 2.5, 10)
    text(model.period, PAGE_W - M, 10, { align: "right" })
    setDraw(LINE)
    doc.setLineWidth(0.2)
    doc.line(M, 12.5, PAGE_W - M, 12.5)
  }
  const newPage = () => {
    doc.addPage()
    runningHeader()
    y = 20
  }
  const ensure = (h: number) => {
    if (y + h > BOTTOM) newPage()
  }
  const sectionTitle = (title: string, note?: string) => {
    ensure(note ? 14 : 9)
    font(12, "bold")
    text(title, M, y + 4)
    y += 6.5
    if (note) {
      font(7.8, "normal", MUTED)
      const lines = wrap(note, CW)
      lines.forEach((l, i) => text(l, M, y + 3 + i * 3.6))
      y += lines.length * 3.6 + 2
    } else {
      y += 1
    }
  }
  const legend = (x: number, yy: number, align: "left" | "right" = "right") => {
    font(7.5, "normal", MUTED)
    const items: [string, RGB][] = [["Podcast", IND], ["Explainer video", AMB]]
    let cx = align === "right" ? x - (doc.getTextWidth("Podcast") + doc.getTextWidth("Explainer video") + 18) : x
    for (const [label, c] of items) {
      setFill(c)
      doc.rect(cx, yy - 2.2, 2.4, 2.4, "F")
      text(label, cx + 3.6, yy)
      cx += doc.getTextWidth(label) + 8.5
    }
  }

  // ---------- charts ----------
  const groupedBars = (x: number, top: number, w: number, h: number) => {
    const base = top + h - 9
    const plotTop = top + 7
    const plotH = base - plotTop
    // gridlines
    font(6.5, "normal", MUTED)
    for (const pct of [0, 50, 100]) {
      const gy = base - (plotH * pct) / 100
      setDraw(pct === 0 ? GREY_BAR : LINE)
      doc.setLineWidth(pct === 0 ? 0.3 : 0.15)
      doc.line(x + 9, gy, x + w, gy)
      text(`${pct}%`, x + 7, gy + 1, { align: "right" })
    }
    const gw = (w - 11) / model.groups.length
    model.groups.forEach((g, i) => {
      const cx = x + 11 + gw * i + gw / 2
      const bars: [number | null, RGB, number][] = [[g.podcast, IND, -5.2], [g.video, AMB, 0.4]]
      for (const [v, c, off] of bars) {
        if (v === null || !Number.isFinite(v)) {
          font(7, "normal", MUTED)
          text("–", cx + off + 2.4, base - 2, { align: "center" })
          continue
        }
        const bh = Math.max(0.4, (plotH * Math.min(100, Math.max(0, v))) / 100)
        setFill(c)
        doc.rect(cx + off, base - bh, 4.8, bh, "F")
        font(7, "bold")
        text(`${Math.round(v)}%`, cx + off + 2.4, base - bh - 1.2, { align: "center" })
      }
      font(7, "normal", MUTED)
      wrap(g.label, gw - 2).forEach((l, k) => text(l, cx, base + 4 + k * 3, { align: "center" }))
    })
    legend(x + w, top + 2)
  }

  const stackedBars = (x: number, top: number, w: number, h: number) => {
    const pts = model.trend.points
    const left = x + 10
    const base = top + h - 9
    const plotTop = top + 6
    const plotH = base - plotTop
    const plotW = w - 10
    const maxTotal = Math.max(0, ...pts.map((p) => p.podcast + p.video))
    if (pts.length === 0 || maxTotal === 0) {
      font(9, "normal", MUTED)
      text("No plays in this period.", x + w / 2, top + h / 2, { align: "center" })
      return
    }
    const { max, step } = niceScale(maxTotal)
    font(6.8, "normal", MUTED)
    for (let v = 0; v <= max + 1e-9; v += step) {
      const gy = base - (plotH * v) / max
      setDraw(v === 0 ? GREY_BAR : LINE)
      doc.setLineWidth(v === 0 ? 0.3 : 0.15)
      doc.line(left, gy, left + plotW, gy)
      text(fmtNum(v), left - 1.6, gy + 1, { align: "right" })
    }
    const slot = plotW / pts.length
    const barW = Math.min(slot * 0.72, 7)
    pts.forEach((p, i) => {
      const bx = left + slot * i + (slot - barW) / 2
      const ph = (plotH * p.podcast) / max
      const vh = (plotH * p.video) / max
      if (p.podcast > 0) { setFill(IND); doc.rect(bx, base - ph, barW, ph, "F") }
      if (p.video > 0) { setFill(AMB); doc.rect(bx, base - ph - vh, barW, vh, "F") }
    })
    font(6.8, "normal", MUTED)
    labelIndexes(pts.length, 6).forEach((i) => text(pts[i].label, left + slot * i + slot / 2, base + 4, { align: "center" }))
    font(6.8, "normal", MUTED)
    text(model.trend.weekly ? "Plays per week" : "Plays per day", x, top + 2)
    legend(x + w, top + 2)
  }

  const heatmap = (x: number, top: number, w: number): number => {
    const { values, max } = model.heat
    const labelW = 9
    const cellW = (w - labelW) / 24
    const cellH = 4.4
    const gap = 0.35
    font(6.6, "normal", MUTED)
    for (let h = 0; h < 24; h += 3) text(String(h).padStart(2, "0"), x + labelW + cellW * h + 0.2, top + 2.4)
    const days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    values.forEach((row, d) => {
      const ry = top + 4.2 + d * (cellH + gap)
      font(7, "normal", MUTED)
      text(days[d], x + labelW - 1.6, ry + 3.2, { align: "right" })
      row.forEach((v, hr) => {
        setFill(v > 0 && max > 0 ? tint(IND, 0.1 + 0.9 * (v / max)) : SOFT)
        doc.rect(x + labelW + cellW * hr + gap / 2, ry, cellW - gap, cellH, "F")
      })
    })
    const bottom = top + 4.2 + 7 * (cellH + gap)
    font(6.8, "normal", MUTED)
    text("Fewer", x + w - 33, bottom + 3.6, { align: "right" })
    ;[0.1, 0.35, 0.65, 1].forEach((a, i) => { setFill(tint(IND, a)); doc.rect(x + w - 31 + i * 5, bottom + 1.2, 4.4, 3, "F") })
    text("More", x + w - 9.5, bottom + 3.6)
    return bottom + 6
  }

  const shareBar = (x: number, yy: number, w: number, pct: number, color: RGB) => {
    setFill(SOFT)
    doc.roundedRect(x, yy, w, 2.6, 1.3, 1.3, "F")
    const fw = Math.max(pct > 0 ? 1.4 : 0, (w * Math.min(100, pct)) / 100)
    if (fw > 0) { setFill(color); doc.roundedRect(x, yy, fw, 2.6, 1.3, 1.3, "F") }
  }

  const table = (opts: Parameters<typeof autoTable>[1]) => {
    autoTable(doc, {
      theme: "plain",
      margin: { left: M, right: M, top: 20, bottom: 16 },
      styles: { font: "helvetica", fontSize: 7.8, cellPadding: { top: 1.9, bottom: 1.9, left: 2, right: 2 }, textColor: INK, overflow: "linebreak", valign: "middle" },
      headStyles: { fillColor: SOFT, textColor: MUTED, fontStyle: "normal", fontSize: 7.2 },
      didDrawPage: () => runningHeader(),
      ...opts,
    })
    y = ((doc as unknown as { lastAutoTable: { finalY: number } }).lastAutoTable.finalY ?? y) + 4
  }
  const hairline = (data: { section: string; cell: { x: number; y: number; width: number; height: number } }) => {
    if (data.section !== "body") return
    setDraw(LINE)
    doc.setLineWidth(0.15)
    doc.line(data.cell.x, data.cell.y + data.cell.height, data.cell.x + data.cell.width, data.cell.y + data.cell.height)
  }

  // =============================== PAGE 1 ===============================
  setFill(BRAND)
  doc.rect(0, 0, PAGE_W, 3, "F")
  const coverLogoW = logo(M, 7, 9.5)
  font(12, "bold", BRAND)
  text("Lucid", M + coverLogoW + 3, 14.4)
  font(8, "normal", MUTED)
  text("Confidential", PAGE_W - M, 13, { align: "right" })
  font(21, "bold")
  text(model.title, M, 26)
  font(11, "normal", MUTED)
  text(`${model.subtitle}  |  ${model.period}`, M, 33)

  // scope box
  const rows = Math.ceil(model.scope.length / 2)
  const boxH = 7 + rows * 10.5
  setFill(SOFT)
  setDraw(LINE)
  doc.setLineWidth(0.2)
  doc.roundedRect(M, 39, CW, boxH, 2.5, 2.5, "FD")
  model.scope.forEach((s, i) => {
    const cx = M + 5 + (i % 2) * (CW / 2)
    const cy = 39 + 7 + Math.floor(i / 2) * 10.5
    font(6.8, "normal", MUTED)
    text(s.label, cx, cy)
    font(9, "normal")
    text(wrap(s.value, CW / 2 - 8)[0] ?? "", cx, cy + 4.2)
  })
  y = 39 + boxH + 6

  // headline numbers
  const kw = (CW - 3 * 4) / 4
  model.kpis.forEach((k, i) => {
    const kx = M + i * (kw + 4)
    setFill([255, 255, 255])
    setDraw(LINE)
    doc.roundedRect(kx, y, kw, 20, 2.5, 2.5, "FD")
    font(7.5, "normal", MUTED)
    text(k.label, kx + 4, y + 6.5)
    font(17, "bold")
    text(k.value, kx + 4, y + 15.5)
  })
  y += 26

  // highlights
  font(10.5, "bold")
  text("Highlights", M, y + 3)
  y += 7
  font(8.8, "normal")
  for (const h of model.highlights) {
    const lines = wrap(h, CW - 6)
    setFill(IND)
    doc.circle(M + 1.3, y + 1.4, 0.8, "F")
    font(8.8, "normal")
    lines.forEach((l, i) => text(l, M + 5, y + 2.4 + i * 4.2))
    y += lines.length * 4.2 + 1.6
  }
  y += 3

  // podcast vs explainer video
  sectionTitle("Podcast vs explainer video", "The main numbers side by side, and how much of each gets played.")
  const tblTop = y
  table({
    startY: y,
    tableWidth: 106,
    margin: { left: M, right: PAGE_W - M - 106, top: 20, bottom: 16 },
    head: [["", "Podcast", "Explainer video", "Both"]],
    body: model.compare.map((r) => [r.label, r.podcast, r.video, r.both]),
    columnStyles: { 0: { cellWidth: 38 }, 1: { cellWidth: 22, halign: "right" }, 2: { cellWidth: 26, halign: "right" }, 3: { cellWidth: 20, halign: "right" } },
    didParseCell: (d) => {
      if (d.section === "head") {
        if (d.column.index === 1) d.cell.styles.textColor = IND
        if (d.column.index === 2) d.cell.styles.textColor = AMB_TXT
        if (d.column.index > 0) d.cell.styles.halign = "right"
      }
      if (d.section === "body" && model.compare[d.row.index]?.strong) d.cell.styles.fontStyle = "bold"
    },
    didDrawCell: hairline as never,
  })
  const tblBottom = y
  groupedBars(M + 112, tblTop, CW - 112, Math.max(58, tblBottom - tblTop - 2))
  font(7, "normal", MUTED)
  text("\"Both\" counts a learner who used both only once.", M, y - 1)
  y += 4

  // =============================== PAGE 2 ===============================
  newPage()
  sectionTitle("Plays over time", "Number of plays each day, for the podcast and the explainer video.")
  stackedBars(M, y, CW, 66)
  y += 70

  sectionTitle(`When people listen and watch (${model.heat.zoneLabel})`, "Each square is an hour of a weekday and shows when plays started. Darker means busier.")
  if (model.heat.total === 0) {
    font(9, "normal", MUTED)
    text("Nothing was played in this period.", M, y + 4)
    y += 10
  } else {
    y = heatmap(M, y, CW)
    if (model.heat.busiest) {
      font(8.6, "normal")
      text(`Busiest time: ${model.heat.busiest}.`, M, y + 3)
      y += 8
    }
  }

  sectionTitle("Languages", "Which languages people play in, and how much of it they really play.")
  if (model.languages.rows.length === 0) {
    font(9, "normal", MUTED)
    text("Nothing was played in this period.", M, y + 4)
    y += 10
  } else {
    for (const l of model.languages.rows) {
      const detail = [l.podcast, l.video].filter(Boolean)
      ensure(7 + detail.length * 3.6)
      font(8.8, "bold")
      text(l.label, M, y + 3)
      shareBar(M + 38, y + 1, 70, l.share, IND)
      font(8.2, "normal")
      text(`${fmtNum(l.plays)} ${l.plays === 1 ? "play" : "plays"} (${Math.round(l.share)}%)`, M + 112, y + 3)
      font(7.4, "normal", MUTED)
      detail.forEach((d, i) => text(d, M + 38, y + 7.2 + i * 3.6))
      y += 6.4 + detail.length * 3.6 + 1.2
    }
    if (model.languages.hidden > 0) {
      font(7.4, "normal", MUTED)
      text(`${model.languages.hidden} more ${model.languages.hidden === 1 ? "language" : "languages"} with fewer plays are not shown.`, M, y + 2)
      y += 6
    }
  }

  ensure(34)
  sectionTitle("Not played yet", "Modules that have a podcast or video, but nobody played it in this period. \"Opened by\" is how many learners opened the module anyway.")
  if (model.unplayed.rows.length === 0) {
    font(9, "normal", MUTED)
    text("Every module with a podcast or video was played at least once.", M, y + 4)
    y += 10
  } else {
    table({
      startY: y,
      head: [["Module", "Available as", "Opened by"]],
      body: model.unplayed.rows.map((r) => [r.module, r.availableAs, r.openers]),
      columnStyles: { 0: { cellWidth: 100 }, 1: { cellWidth: 56 }, 2: { cellWidth: 26, halign: "right" } },
      didParseCell: (d) => { if (d.section === "head" && d.column.index === 2) d.cell.styles.halign = "right" },
      didDrawCell: hairline as never,
    })
    if (model.unplayed.note) { font(7.4, "normal", MUTED); text(model.unplayed.note, M, y - 1.5); y += 2 }
  }


  // =============================== MODULES ===============================
  newPage()
  sectionTitle("Modules", "Every module that was played, one line for the podcast and one for the explainer video, most played first.")
  if (model.modules.rows.length === 0) {
    font(9, "normal", MUTED)
    text("Nothing was played in this period.", M, y + 4)
    y += 10
  } else {
    const mods = model.modules.rows
    table({
      startY: y,
      head: [["Module", "Type", "Plays", "Learners", "Finished it", "Actually played", "How far they got", "Tried it"]],
      body: mods.map((r) => [r.name, r.type === "podcast" ? "Podcast" : "Explainer video", fmtNum(r.plays), fmtNum(r.learners), r.finished, r.played === null ? "–" : `${Math.round(r.played)}%`, r.reached === null ? "–" : `${Math.round(r.reached)}%`, r.tried]),
      columnStyles: {
        0: { cellWidth: 48 },
        1: { cellWidth: 26, cellPadding: { top: 1.9, bottom: 1.9, left: 5, right: 2 } },
        2: { cellWidth: 12, halign: "right" },
        3: { cellWidth: 15, halign: "right" },
        4: { cellWidth: 16, halign: "right" },
        5: { cellWidth: 24, cellPadding: { top: 1.9, bottom: 1.9, left: 13, right: 1 } },
        6: { cellWidth: 24, cellPadding: { top: 1.9, bottom: 1.9, left: 13, right: 1 } },
        7: { cellWidth: 17, halign: "right" },
      },
      didParseCell: (d) => {
        if (d.section === "head" && [2, 3, 4, 7].includes(d.column.index)) d.cell.styles.halign = "right"
        if (d.section === "head" && [5, 6].includes(d.column.index)) d.cell.styles.cellPadding = { top: 1.9, bottom: 1.9, left: 2, right: 1 }
      },
      didDrawCell: (d) => {
        hairline(d as never)
        if (d.section !== "body") return
        const r = mods[d.row.index]
        if (!r) return
        const mid = d.cell.y + d.cell.height / 2
        if (d.column.index === 1) {
          setFill(r.type === "podcast" ? IND : AMB)
          doc.circle(d.cell.x + 2.6, mid, 0.9, "F")
        }
        if (d.column.index === 5 || d.column.index === 6) {
          const v = d.column.index === 5 ? r.played : r.reached
          setFill(SOFT)
          doc.roundedRect(d.cell.x + 1.6, mid - 1, 10, 2, 1, 1, "F")
          if (v !== null && v > 0) {
            setFill(d.column.index === 5 ? (r.type === "podcast" ? IND : AMB) : GREY_BAR)
            doc.roundedRect(d.cell.x + 1.6, mid - 1, Math.max(0.8, (10 * Math.min(100, v)) / 100), 2, 1, 1, "F")
          }
        }
      },
    })
    if (model.modules.note) {
      font(7.4, "normal", MUTED)
      wrap(model.modules.note, CW).forEach((l, i) => text(l, M, y + 1 + i * 3.4))
      y += 6
    }
  }

  // ======================= QUIZ, NOT PLAYED, DATA, GUIDE =======================
  ensure(40)
  sectionTitle("Podcast, video and quiz results", "Learners grouped by what they played before their latest quiz attempt, and the share who passed. A comparison, not proof: learners choose what to play.")
  if (model.quiz.rows.length === 0) {
    font(9, "normal", MUTED)
    text("No module had a podcast or video played before a quiz in this period.", M, y + 4)
    y += 10
  } else {
    table({
      startY: y,
      head: [["Module", "Podcast only", "Video only", "Podcast and video", "Neither"]],
      body: model.quiz.rows.map((r) => [r.module, ...r.cells]),
      columnStyles: { 0: { cellWidth: 46 }, 1: { cellWidth: 34 }, 2: { cellWidth: 34 }, 3: { cellWidth: 34 }, 4: { cellWidth: 34 } },
      didDrawCell: hairline as never,
    })
    if (model.quiz.note) { font(7.4, "normal", MUTED); text(model.quiz.note, M, y - 1.5); y += 2 }
  }

  ensure(34)
  sectionTitle("About the data")
  font(8.4, "normal")
  const facts: [string, string][] = [
    ["Last play recorded", model.dataNotes.lastPlay],
    ["Recording started", `${model.dataNotes.recordingStarted}. There is no data from before this date, and learners who have not updated the mobile app are not counted until they do.`],
  ]
  for (const [k, v] of facts) {
    font(8.2, "normal")
    const lines = wrap(v, CW - 40)
    ensure(lines.length * 4 + 2)
    font(8.2, "bold")
    text(k, M, y + 3)
    font(8.2, "normal")
    lines.forEach((l, i) => text(l, M + 40, y + 3 + i * 4))
    y += lines.length * 4 + 1.6
  }
  if (model.dataNotes.platforms.length > 0) {
    ensure(model.dataNotes.platforms.length * 6 + 4)
    font(8.2, "bold")
    text("Where it was played", M, y + 3)
    model.dataNotes.platforms.forEach((p, i) => {
      font(8.2, "normal")
      text(p.label, M + 40, y + 3 + i * 5.6)
      shareBar(M + 72, y + 1.2 + i * 5.6, 60, p.share, IND)
      text(`${fmtNum(p.plays)} plays (${Math.round(p.share)}%)`, M + 136, y + 3 + i * 5.6)
    })
    y += model.dataNotes.platforms.length * 5.6 + 3
  }
  if (model.dataNotes.stale) {
    font(8, "normal", AMB_TXT)
    wrap(model.dataNotes.stale, CW).forEach((l, i) => { ensure(5); text(l, M, y + 3 + i * 4) })
    y += 8
  }

  // how to read this report
  ensure(30)
  sectionTitle("How to read this report")
  const colW = (CW - 8) / 2
  for (let i = 0; i < model.glossary.length; i += 2) {
    const pair = model.glossary.slice(i, i + 2)
    font(7.6, "normal", MUTED)
    const blocks = pair.map((g) => wrap(g.text, colW))
    const h = Math.max(...blocks.map((b) => b.length)) * 3.7 + 6.5
    ensure(h)
    pair.forEach((g, k) => {
      const gx = M + k * (colW + 8)
      font(8.2, "bold")
      text(g.term, gx, y + 3)
      font(7.6, "normal", MUTED)
      blocks[k].forEach((l, j) => text(l, gx, y + 7 + j * 3.7))
    })
    y += h
  }

  // ---------- footers ----------
  const total = doc.getNumberOfPages()
  for (let p = 1; p <= total; p++) {
    doc.setPage(p)
    setDraw(LINE)
    doc.setLineWidth(0.2)
    doc.line(M, FOOTER_Y - 4, PAGE_W - M, FOOTER_Y - 4)
    font(7.2, "normal", MUTED)
    text(`Lucid  |  Content insights report  |  Confidential  |  Generated ${model.generatedAt}`, M, FOOTER_Y)
    text(`Page ${p} of ${total}`, PAGE_W - M, FOOTER_Y, { align: "right" })
  }
  return doc
}

/** File name such as "content-insights-all-companies-30-nov-2026-to-29-dec-2026.pdf". */
export function reportFileName(model: ReportModel): string {
  const company = model.scope.find((s) => s.label === "Company")?.value ?? "report"
  return `content-insights-${slug(company, 28)}-${slug(model.period.replace("–", "to"), 40)}.pdf`
}

export function downloadReport(model: ReportModel): string {
  const doc = buildReportPdf(model)
  const name = reportFileName(model)
  doc.save(name)
  return name
}
