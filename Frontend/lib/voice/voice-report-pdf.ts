import jsPDF from 'jspdf';
import autoTable from 'jspdf-autotable';
import type { VoiceInteractionDetail } from '@/lib/voice/reports-api';

function maskPhoneSafe(raw: string | null | undefined): string {
  const s = String(raw || '').trim();
  if (!s) return '****';
  if (s.includes('*')) return s;
  if (s.length <= 4) return '****';
  return `${'*'.repeat(s.length - 4)}${s.slice(-4)}`;
}

function scrubPiiText(text: string): string {
  return text
    .replace(/\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g, '[REDACTED_EMAIL]')
    .replace(/(?:\+\d{1,3}[-.\s]?)?(?:\(?\d{3,5}\)?[-.\s]?)?\d{3,5}[-.\s]?\d{4,5}\b/g, '[REDACTED_PHONE]');
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  return `${m}m ${s % 60}s`;
}

function formatDateTime(ts: string | null | undefined): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function sanitizeFileSegment(val: string | null | undefined, fallback: string): string {
  const cleaned = String(val || '')
    .trim()
    .replace(/[^a-zA-Z0-9]+/g, '_')
    .replace(/^_+|_+$/g, '');
  return cleaned || fallback;
}

function formatSectionValue(val: unknown): string[] {
  if (val === null || val === undefined) return [];
  if (Array.isArray(val)) {
    return val
      .map((item) => scrubPiiText(typeof item === 'string' ? item : JSON.stringify(item)))
      .filter(Boolean)
      .map((item) => `• ${item}`);
  }
  if (typeof val === 'object') {
    return Object.entries(val as Record<string, unknown>)
      .filter(([, v]) => v !== null && v !== undefined && v !== '')
      .map(([k, v]) => `• ${k}: ${scrubPiiText(typeof v === 'string' ? v : JSON.stringify(v))}`);
  }
  const str = scrubPiiText(String(val).trim());
  return str ? [str] : [];
}

export function downloadVoiceInteractionPdf(
  detail: VoiceInteractionDetail,
  fallbackContactLabel?: string | null
): void {
  const doc = new jsPDF('p', 'mm', 'a4');
  const pageWidth = doc.internal.pageSize.getWidth();
  const pageHeight = doc.internal.pageSize.getHeight();
  const margin = 15;
  const contentWidth = pageWidth - margin * 2;
  const generatedAt = new Date().toLocaleString();
  let y = 0;

  const colors = {
    navy: [15, 23, 42] as [number, number, number],
    blue: [37, 99, 235] as [number, number, number],
    darkGray: [30, 41, 59] as [number, number, number],
    medGray: [100, 116, 139] as [number, number, number],
    lightBg: [248, 250, 252] as [number, number, number],
    white: [255, 255, 255] as [number, number, number],
  };

  const checkPageBreak = (neededHeight: number) => {
    if (y + neededHeight > pageHeight - 18) {
      doc.addPage();
      y = margin;
    }
  };

  const drawSectionHeading = (title: string) => {
    checkPageBreak(18);
    doc.setFillColor(...colors.navy);
    doc.roundedRect(margin, y, contentWidth, 8, 1.5, 1.5, 'F');
    doc.setFont('helvetica', 'bold');
    doc.setFontSize(10.5);
    doc.setTextColor(...colors.white);
    doc.text(title, margin + 4, y + 5.5);
    y += 12;
  };

  const drawParagraphs = (lines: string[]) => {
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(9.5);
    doc.setTextColor(...colors.darkGray);
    for (const rawLine of lines) {
      const wrapped = doc.splitTextToSize(rawLine, contentWidth - 4);
      for (const w of wrapped) {
        checkPageBreak(6);
        doc.text(w, margin + 2, y);
        y += 5;
      }
      y += 1.5;
    }
    y += 2;
  };

  // ── Header Banner ──
  doc.setFillColor(...colors.navy);
  doc.rect(0, 0, pageWidth, 30, 'F');
  doc.setFont('helvetica', 'bold');
  doc.setFontSize(16);
  doc.setTextColor(...colors.white);
  doc.text('LUCID', margin, 12);
  doc.setFontSize(12);
  doc.setFont('helvetica', 'normal');
  doc.text('Voice Agent Interaction Report', margin, 20);
  doc.setFontSize(8.5);
  doc.setTextColor(203, 213, 225);
  doc.text(`Generated: ${generatedAt}`, pageWidth - margin, 20, { align: 'right' });
  y = 38;

  // ── User & Interaction Details ──
  const resolvedUserName = detail.user_name || (fallbackContactLabel && !fallbackContactLabel.includes('*') ? fallbackContactLabel : 'Authorized User');
  const resolvedMaskedPhone = maskPhoneSafe(detail.masked_phone || (fallbackContactLabel?.includes('*') ? fallbackContactLabel : null));

  drawSectionHeading('User & Interaction Details');
  autoTable(doc, {
    startY: y,
    margin: { left: margin, right: margin },
    theme: 'grid',
    styles: { fontSize: 8.5, cellPadding: 2.5, textColor: colors.darkGray },
    headStyles: { fillColor: colors.lightBg, textColor: colors.navy, fontStyle: 'bold' },
    columnStyles: { 0: { fontStyle: 'bold', cellWidth: 48 }, 1: { cellWidth: contentWidth - 48 } },
    body: [
      ['User Name', scrubPiiText(resolvedUserName)],
      ['Phone Number (Masked)', resolvedMaskedPhone],
      ['Interaction ID', detail.interaction_id],
      ['Voice Agent', detail.agent_name],
      ['Call Direction', detail.direction === 'inbound' ? 'Inbound' : 'Outbound'],
      ['Call Date & Time', formatDateTime(detail.created_at)],
      ['Call Duration', formatDuration(detail.duration_seconds)],
      ['Call Outcome', detail.outcome || detail.status || '—'],
      ['Report Generated At', generatedAt],
    ],
  });
  y = ((doc as unknown as { lastAutoTable?: { finalY: number } }).lastAutoTable?.finalY ?? y) + 8;

  // ── Gemini-Generated Report Sections ──
  const g = detail.gemini_report || {};
  const reportSections: Array<[string, unknown]> = [
    ['Executive Summary', g.executive_summary ?? detail.summary],
    ['User Intent', g.user_intent],
    ['Conversation Highlights', g.conversation_highlights],
    ['Key Findings', g.key_findings],
    ['Sentiment Analysis', g.sentiment_analysis],
    ['Call Outcome', g.call_outcome ?? detail.outcome],
    ['Follow-up Recommendations', g.follow_up_recommendations],
    ['Overall Assessment', g.overall_assessment ?? detail.evaluation?.feedback],
  ];

  const populatedSections = reportSections
    .map(([title, val]) => [title, formatSectionValue(val)] as [string, string[]])
    .filter(([, lines]) => lines.length > 0);

  if (populatedSections.length > 0) {
    drawSectionHeading('Gemini Voice Agent Report');
    for (const [subTitle, lines] of populatedSections) {
      checkPageBreak(14);
      doc.setFont('helvetica', 'bold');
      doc.setFontSize(9.5);
      doc.setTextColor(...colors.blue);
      doc.text(subTitle, margin + 2, y);
      y += 5.5;
      drawParagraphs(lines);
    }
  }

  // ── Output Variables ──
  const outputEntries = Object.entries(detail.output_variables || {}).filter(
    ([, v]) => v !== null && v !== undefined && v !== ''
  );
  if (outputEntries.length > 0) {
    drawSectionHeading('Extracted Output Variables');
    autoTable(doc, {
      startY: y,
      margin: { left: margin, right: margin },
      theme: 'striped',
      styles: { fontSize: 8.5, cellPadding: 2.5, textColor: colors.darkGray },
      headStyles: { fillColor: colors.lightBg, textColor: colors.navy, fontStyle: 'bold' },
      head: [['Variable', 'Value']],
      body: outputEntries.map(([k, v]) => [
        k,
        scrubPiiText(typeof v === 'string' ? v : JSON.stringify(v)),
      ]),
    });
    y = ((doc as unknown as { lastAutoTable?: { finalY: number } }).lastAutoTable?.finalY ?? y) + 8;
  }

  // ── Evaluation Metrics ──
  if (detail.evaluation && (detail.evaluation.score !== null || detail.evaluation.feedback)) {
    drawSectionHeading('Evaluation & Performance');
    const evalRows: Array<[string, string]> = [];
    if (detail.evaluation.score !== null) evalRows.push(['Score', String(detail.evaluation.score)]);
    if (detail.evaluation.strengths?.length) {
      evalRows.push(['Strengths', detail.evaluation.strengths.map((s) => scrubPiiText(s)).join('; ')]);
    }
    if (detail.evaluation.weaknesses?.length) {
      evalRows.push(['Areas for Improvement', detail.evaluation.weaknesses.map((w) => scrubPiiText(w)).join('; ')]);
    }
    if (detail.evaluation.feedback) evalRows.push(['Feedback', scrubPiiText(detail.evaluation.feedback)]);
    autoTable(doc, {
      startY: y,
      margin: { left: margin, right: margin },
      theme: 'grid',
      styles: { fontSize: 8.5, cellPadding: 2.5, textColor: colors.darkGray },
      columnStyles: { 0: { fontStyle: 'bold', cellWidth: 48 } },
      body: evalRows,
    });
    y = ((doc as unknown as { lastAutoTable?: { finalY: number } }).lastAutoTable?.finalY ?? y) + 8;
  }

  // ── Conversation Transcript ──
  if (detail.transcript_turns && detail.transcript_turns.length > 0) {
    drawSectionHeading('Conversation Transcript');
    autoTable(doc, {
      startY: y,
      margin: { left: margin, right: margin },
      theme: 'striped',
      styles: { fontSize: 8, cellPadding: 2.5, textColor: colors.darkGray },
      headStyles: { fillColor: colors.lightBg, textColor: colors.navy, fontStyle: 'bold' },
      columnStyles: { 0: { fontStyle: 'bold', cellWidth: 28 }, 1: { cellWidth: contentWidth - 28 } },
      head: [['Speaker', 'Message']],
      body: detail.transcript_turns.map((t) => [t.speaker, scrubPiiText(t.text)]),
    });
  }

  // ── Page Numbers & Footer ──
  const pageCount = doc.getNumberOfPages();
  for (let i = 1; i <= pageCount; i += 1) {
    doc.setPage(i);
    doc.setFont('helvetica', 'normal');
    doc.setFontSize(8);
    doc.setTextColor(...colors.medGray);
    doc.text('Lucid Voice Agent Reports — Confidential', margin, pageHeight - 8);
    doc.text(`Page ${i} of ${pageCount}`, pageWidth - margin, pageHeight - 8, { align: 'right' });
  }

  const userSlug = sanitizeFileSegment(detail.user_name || fallbackContactLabel, 'User');
  const idSlug = sanitizeFileSegment(detail.interaction_id, 'Interaction');
  doc.save(`Voice_Report_${userSlug}_${idSlug}.pdf`);
}
