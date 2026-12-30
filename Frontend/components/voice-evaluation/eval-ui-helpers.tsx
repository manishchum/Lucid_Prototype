'use client';

import React from 'react';
import type { EvaluationDecision, Severity } from '@/lib/voice/evaluations-api';

export const METRIC_LABELS: Record<string, string> = {
  conversation_flow: 'Conversation Flow',
  question_coverage: 'Question Coverage',
  response_handling: 'Response Handling',
  guardrail_compliance: 'Guardrail Compliance',
  summary_accuracy: 'Summary Accuracy',
  background_noise: 'Background Noise',
};

export function formatMetricName(name: string): string {
  return METRIC_LABELS[name] || name.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

export function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return '—';
  return `${Math.round(score * 100)}%`;
}

export function formatDateTime(ts: string | null | undefined): string {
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

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
  const mins = Math.floor(seconds / 60);
  const secs = Math.round(seconds % 60);
  return mins > 0 ? `${mins}m ${secs}s` : `${secs}s`;
}

export function DecisionBadge({ decision }: { decision: EvaluationDecision }) {
  const styles: Record<EvaluationDecision, string> = {
    PASS: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    FAIL: 'bg-red-50 text-red-700 border-red-200',
    REVIEW_REQUIRED: 'bg-amber-50 text-amber-700 border-amber-200',
    INCONCLUSIVE: 'bg-slate-100 text-slate-600 border-slate-200',
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-xs font-medium border ${
        styles[decision] || styles.INCONCLUSIVE
      }`}
    >
      {decision}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  const styles: Record<Severity, string> = {
    critical: 'bg-red-50 text-red-700 border-red-200',
    high: 'bg-orange-50 text-orange-700 border-orange-200',
    medium: 'bg-amber-50 text-amber-700 border-amber-200',
    low: 'bg-slate-100 text-slate-600 border-slate-200',
  };
  return (
    <span
      className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium uppercase tracking-wide border ${
        styles[severity] || styles.low
      }`}
    >
      {severity}
    </span>
  );
}

export function ScoreBar({
  score,
  threshold,
  inconclusive,
}: {
  score: number | null;
  threshold: number;
  inconclusive?: boolean;
}) {
  if (inconclusive || score === null) {
    return <div className="h-1.5 w-full rounded-full bg-slate-100" />;
  }
  const pct = Math.max(0, Math.min(100, Math.round(score * 100)));
  const passed = score >= threshold;
  return (
    <div className="relative h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
      <div
        className={`h-full rounded-full transition-all ${passed ? 'bg-[#2563EB]' : 'bg-red-500'}`}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}

export function formatCampaignOptionLabel(c: { name: string; status?: string }): string {
  if (!c.status) return c.name;
  const label = c.status.charAt(0).toUpperCase() + c.status.slice(1).toLowerCase();
  return `${c.name} (${label})`;
}

export function parseTurnNumbers(turnRef?: string | null): number[] {
  if (!turnRef) return [];
  const matches = turnRef.match(/\d+/g);
  return matches ? matches.map((n) => Number(n)).filter((n) => !Number.isNaN(n)) : [];
}
