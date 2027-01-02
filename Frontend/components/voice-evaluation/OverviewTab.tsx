'use client';

import React from 'react';
import { AlertTriangle, CheckCircle2, Clock, HelpCircle, Search } from 'lucide-react';
import type {
  EvaluationSummaryResponse,
  InteractionEvaluationResult,
} from '@/lib/voice/evaluations-api';
import {
  DecisionBadge,
  formatCampaignOptionLabel,
  formatDateTime,
  formatMetricName,
  formatScore,
  SeverityBadge,
} from './eval-ui-helpers';

interface OverviewTabProps {
  summary: EvaluationSummaryResponse | null;
  globalSummary?: EvaluationSummaryResponse | null;
  loading: boolean;
  error: string | null;
  recentResults: InteractionEvaluationResult[];
  recentTotal: number;
  recentLoading: boolean;
  reviewedIds?: Set<string>;
  agents: Array<{ id: string; name: string }>;
  campaigns: Array<{ id: string; name: string; status?: string }>;
  agentFilter: string;
  campaignFilter: string;
  decisionFilter: string;
  searchQuery: string;
  onAgentFilterChange: (val: string) => void;
  onCampaignFilterChange: (val: string) => void;
  onDecisionFilterChange: (val: string) => void;
  onSearchChange: (val: string) => void;
  onInspectInteraction: (interactionId: string, agentId?: string | null) => void;
}

function formatPct(value: number | null | undefined): string {
  if (value === null || value === undefined || Number.isNaN(value)) return '—';
  return `${(value * 100).toFixed(2)}%`;
}

function OutcomesDonut({
  total,
  passed,
  failed,
  reviewRequired,
  inconclusive,
}: {
  total: number;
  passed: number;
  failed: number;
  reviewRequired: number;
  inconclusive: number;
}) {
  const size = 152;
  const strokeWidth = 13;
  const radius = (size - strokeWidth) / 2;
  const circumference = 2 * Math.PI * radius;

  const segments = [
    { key: 'passed', label: 'Passed', count: passed, color: '#16A34A' },
    { key: 'failed', label: 'Failed', count: failed, color: '#DC2626' },
    { key: 'review', label: 'Review Required', count: reviewRequired, color: '#D97706' },
    { key: 'inconclusive', label: 'Inconclusive', count: inconclusive, color: '#94A3B8' },
  ];

  let accumulatedOffset = 0;

  return (
    <div className="flex flex-col sm:flex-row items-center gap-6 pt-2">
      <div className="relative shrink-0" style={{ width: size, height: size }}>
        <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`} className="-rotate-90">
          <circle
            cx={size / 2}
            cy={size / 2}
            r={radius}
            fill="none"
            stroke="#F1F5F9"
            strokeWidth={strokeWidth}
          />
          {total > 0 &&
            segments.map((seg) => {
              if (seg.count <= 0) return null;
              const segLength = (seg.count / total) * circumference;
              const dashArray = `${segLength} ${circumference - segLength}`;
              const dashOffset = -accumulatedOffset;
              accumulatedOffset += segLength;
              return (
                <circle
                  key={seg.key}
                  cx={size / 2}
                  cy={size / 2}
                  r={radius}
                  fill="none"
                  stroke={seg.color}
                  strokeWidth={strokeWidth}
                  strokeDasharray={dashArray}
                  strokeDashoffset={dashOffset}
                  strokeLinecap="butt"
                />
              );
            })}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center pointer-events-none">
          <span className="text-2xl font-bold text-slate-900 leading-none">{total}</span>
          <span className="text-xs text-slate-500 mt-1">calls</span>
        </div>
      </div>

      <div className="flex-1 w-full space-y-2.5">
        {segments.map((seg) => {
          const pct = total > 0 ? ((seg.count / total) * 100).toFixed(1) : '0.0';
          return (
            <div key={seg.key} className="flex items-center justify-between text-xs gap-3">
              <div className="flex items-center gap-2 min-w-0">
                <span
                  className="w-2.5 h-2.5 rounded-full shrink-0"
                  style={{ backgroundColor: seg.color }}
                />
                <span className="text-slate-700 truncate">{seg.label}</span>
              </div>
              <div className="flex items-center gap-4 shrink-0 tabular-nums">
                <span className="font-semibold text-slate-900 w-6 text-right">{seg.count}</span>
                <span className="text-slate-400 w-10 text-right">{pct}%</span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

function CampaignStatusBadge({ status }: { status?: string }) {
  if (!status) return null;
  const norm = status.toLowerCase();
  const label = status.charAt(0).toUpperCase() + status.slice(1).toLowerCase();
  const style =
    norm === 'active'
      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
      : norm === 'paused'
      ? 'bg-amber-50 text-amber-700 border-amber-200'
      : 'bg-slate-100 text-slate-600 border-slate-200';
  return (
    <span
      className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-medium border shrink-0 ${style}`}
    >
      {label}
    </span>
  );
}

export function OverviewTab({
  summary,
  globalSummary,
  loading,
  error,
  recentResults,
  recentTotal,
  recentLoading,
  reviewedIds,
  agents,
  campaigns,
  agentFilter,
  campaignFilter,
  decisionFilter,
  searchQuery,
  onAgentFilterChange,
  onCampaignFilterChange,
  onDecisionFilterChange,
  onSearchChange,
  onInspectInteraction,
}: OverviewTabProps) {
  if (loading) {
    return (
      <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-8 text-center text-sm text-[#64748B]">
        Loading evaluation overview...
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-red-50/90 backdrop-blur-[16px] border border-red-200 rounded-[16px] p-4 text-xs text-red-700">
        {error}
      </div>
    );
  }

  const metrics = Object.entries(summary?.metric_performance || {});
  const passRateFormatted = `${Number(summary?.pass_rate ?? 0).toFixed(2)}%`;
  const comparisonSource = globalSummary || summary;
  const byCampaign = comparisonSource?.by_campaign || {};

  const campaignCards = campaigns
    .map((c) => {
      const stats = byCampaign[c.id];
      const totalCalls = stats?.total ?? 0;
      const evaluable = (stats?.passed ?? 0) + (stats?.failed ?? 0);
      const passRate =
        evaluable > 0 ? Math.round(((stats?.passed ?? 0) / evaluable) * 1000) / 10 : null;
      return {
        id: c.id,
        name: c.name,
        status: c.status,
        totalCalls,
        passRate,
      };
    })
    .sort((a, b) => b.totalCalls - a.totalCalls);

  return (
    <div className="space-y-6">
      {/* Interactive Campaign Comparison Cards */}
      {campaignCards.length > 0 && (
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Campaigns — Click to filter metrics
            </h3>
          </div>

          <div className="flex items-stretch gap-3 overflow-x-auto pb-1">
            {/* All Campaigns Card */}
            <button
              type="button"
              onClick={() => onCampaignFilterChange('all')}
              className={`min-w-[185px] text-left rounded-[16px] border p-4 backdrop-blur-[18px] transition-all duration-200 motion-reduce:transition-none motion-reduce:hover:translate-y-0 shrink-0 ${
                campaignFilter === 'all'
                  ? 'border-[#2563EB] bg-white/95 ring-2 ring-[#2563EB]/15 shadow-[0_8px_24px_-6px_rgba(37,99,235,0.16)]'
                  : 'border-[#E2E8F0]/80 bg-white/80 shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] hover:-translate-y-0.5 hover:border-slate-300'
              }`}
            >
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-[#0F172A] truncate">
                  All Campaigns
                </span>
              </div>
              <div className="mt-2.5 flex items-baseline justify-between gap-2">
                <span className="text-xl font-bold text-[#0F172A] tabular-nums">
                  {Number(comparisonSource?.pass_rate ?? 0).toFixed(1)}%
                </span>
                <span className="text-[11px] text-[#64748B] tabular-nums">
                  {comparisonSource?.total_calls ?? 0} calls
                </span>
              </div>
              <div className="mt-2.5 h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
                <div
                  className="h-full rounded-full bg-[#2563EB] transition-all duration-200"
                  style={{
                    width: `${Math.max(0, Math.min(100, Number(comparisonSource?.pass_rate ?? 0)))}%`,
                  }}
                />
              </div>
            </button>

            {campaignCards.map((c) => {
              const isSelected = campaignFilter === c.id;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onCampaignFilterChange(isSelected ? 'all' : c.id)}
                  className={`min-w-[225px] max-w-[260px] text-left rounded-[16px] border p-4 backdrop-blur-[18px] transition-all duration-200 motion-reduce:transition-none motion-reduce:hover:translate-y-0 shrink-0 ${
                    isSelected
                      ? 'border-[#2563EB] bg-white/95 ring-2 ring-[#2563EB]/15 shadow-[0_8px_24px_-6px_rgba(37,99,235,0.16)]'
                      : 'border-[#E2E8F0]/80 bg-white/80 shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] hover:-translate-y-0.5 hover:border-slate-300'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span title={c.name} className="text-xs font-semibold text-[#0F172A] truncate">
                      {c.name}
                    </span>
                    <CampaignStatusBadge status={c.status} />
                  </div>
                  <div className="mt-2.5 flex items-baseline justify-between gap-2">
                    <span className="text-xl font-bold text-[#0F172A] tabular-nums">
                      {c.passRate !== null ? `${c.passRate.toFixed(1)}%` : '—'}
                    </span>
                    <span className="text-[11px] text-[#64748B] tabular-nums">
                      {c.totalCalls} {c.totalCalls === 1 ? 'call' : 'calls'}
                    </span>
                  </div>
                  <div className="mt-2.5 h-1.5 w-full rounded-full bg-slate-100 overflow-hidden">
                    <div
                      className={`h-full rounded-full transition-all duration-200 ${
                        c.passRate !== null && c.passRate < 70 ? 'bg-red-500' : 'bg-[#2563EB]'
                      }`}
                      style={{ width: `${c.passRate ?? 0}%` }}
                    />
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      )}

      {!summary || summary.total_calls === 0 ? (
        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-8 text-center text-sm text-[#64748B]">
          No evaluated calls found in this range. Click &ldquo;Run Evaluation&rdquo; to evaluate completed calls.
        </div>
      ) : (
        <>
          {/* 4 KPI Cards */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-4 sm:p-5 transition-all duration-200 hover:-translate-y-0.5 motion-reduce:transition-none motion-reduce:hover:translate-y-0">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[#64748B]">Pass Rate</span>
                <span className="w-7 h-7 rounded-[10px] bg-blue-50 text-[#2563EB] flex items-center justify-center">
                  <CheckCircle2 className="w-4 h-4" />
                </span>
              </div>
              <div className="text-2xl font-bold text-[#0F172A] mt-2 tracking-tight tabular-nums">
                {passRateFormatted}
              </div>
              <div className="text-xs text-[#64748B] mt-1">
                {summary.passed_calls} of {summary.total_calls} calls
              </div>
            </div>

            <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-4 sm:p-5 transition-all duration-200 hover:-translate-y-0.5 motion-reduce:transition-none motion-reduce:hover:translate-y-0">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[#64748B]">Failed</span>
                <span className="w-7 h-7 rounded-[10px] bg-red-50 text-red-600 flex items-center justify-center">
                  <AlertTriangle className="w-4 h-4" />
                </span>
              </div>
              <div className="text-2xl font-bold text-red-600 mt-2 tracking-tight tabular-nums">
                {summary.failed_calls}
              </div>
              <div className="text-xs text-[#64748B] mt-1">Requires attention</div>
            </div>

            <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-4 sm:p-5 transition-all duration-200 hover:-translate-y-0.5 motion-reduce:transition-none motion-reduce:hover:translate-y-0">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[#64748B]">Review Required</span>
                <span className="w-7 h-7 rounded-[10px] bg-amber-50 text-amber-600 flex items-center justify-center">
                  <Clock className="w-4 h-4" />
                </span>
              </div>
              <div className="text-2xl font-bold text-amber-600 mt-2 tracking-tight tabular-nums">
                {summary.review_required_calls}
              </div>
              <div className="text-xs text-[#64748B] mt-1">Pending manual check</div>
            </div>

            <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-4 sm:p-5 transition-all duration-200 hover:-translate-y-0.5 motion-reduce:transition-none motion-reduce:hover:translate-y-0">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-medium text-[#64748B]">Inconclusive</span>
                <span className="w-7 h-7 rounded-[10px] bg-slate-100 text-[#64748B] flex items-center justify-center">
                  <HelpCircle className="w-4 h-4" />
                </span>
              </div>
              <div className="text-2xl font-bold text-[#0F172A] mt-2 tracking-tight tabular-nums">
                {summary.inconclusive_calls}
              </div>
              <div className="text-xs text-[#64748B] mt-1">Insufficient signal</div>
            </div>
          </div>

          {/* Metric Performance + Evaluation Outcomes */}
          <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_24px_-6px_rgba(15,23,42,0.06)] p-6">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-8">
              {/* Left: Metric Performance */}
              <div className="lg:col-span-7 space-y-4">
                <div>
                  <h3 className="text-base font-semibold text-[#0F172A]">Metric Performance</h3>
                  <p className="text-xs text-[#64748B] mt-0.5">Average score across evaluated calls</p>
                </div>

                <div className="space-y-1.5">
                  {metrics.map(([name, perf]) => {
                    const avg = perf.average_score;
                    const pct =
                      avg !== null && avg !== undefined && !Number.isNaN(avg)
                        ? Math.max(0, Math.min(100, avg * 100))
                        : 0;
                    const isLow = avg !== null && avg !== undefined && avg < 0.7;

                    return (
                      <div
                        key={name}
                        className="space-y-1.5 rounded-[10px] px-2.5 py-2 -mx-2.5 hover:bg-slate-50/80 transition-colors duration-200"
                      >
                        <div className="flex items-center justify-between text-xs">
                          <span className="font-medium text-[#0F172A]">{formatMetricName(name)}</span>
                          <span className="font-semibold text-[#0F172A] tabular-nums">
                            {formatPct(avg)}
                          </span>
                        </div>
                        <div className="h-2 w-full rounded-full bg-slate-100 overflow-hidden">
                          <div
                            className={`h-full rounded-full transition-all duration-200 ${
                              isLow ? 'bg-red-500' : 'bg-[#2563EB]'
                            }`}
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>

              {/* Right: Evaluation Outcomes Donut */}
              <div className="lg:col-span-5 lg:border-l lg:border-[#E2E8F0]/80 lg:pl-8 space-y-4">
                <div>
                  <h3 className="text-base font-semibold text-[#0F172A]">Evaluation Outcomes</h3>
                  <p className="text-xs text-[#64748B] mt-0.5">
                    Distribution across {summary.total_calls} evaluated calls
                  </p>
                </div>

                <OutcomesDonut
                  total={summary.total_calls}
                  passed={summary.passed_calls}
                  failed={summary.failed_calls}
                  reviewRequired={summary.review_required_calls}
                  inconclusive={summary.inconclusive_calls}
                />
              </div>
            </div>
          </div>

          {/* Recent Evaluations */}
          <div className="space-y-3">
            <h3 className="text-base font-semibold text-[#0F172A]">
              Recent Evaluations — {recentTotal || summary.total_calls} calls
            </h3>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <select
                value={decisionFilter}
                onChange={(e) => onDecisionFilterChange(e.target.value)}
                aria-label="Filter by outcome"
                className="rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/85 backdrop-blur-[12px] text-[#0F172A] focus:outline-none focus:border-[#2563EB]"
              >
                <option value="all">All Outcomes</option>
                <option value="PASS">Passed</option>
                <option value="FAIL">Failed</option>
                <option value="REVIEW_REQUIRED">Review Required</option>
                <option value="INCONCLUSIVE">Inconclusive</option>
              </select>

              <div className="relative">
                <Search className="w-3.5 h-3.5 text-[#64748B] absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => onSearchChange(e.target.value)}
                  placeholder="Search by Interaction ID, Name, or Phone"
                  className="w-full pl-8 pr-3 py-2 text-xs rounded-[10px] border border-[#E2E8F0] bg-white/85 backdrop-blur-[12px] text-[#0F172A] focus:outline-none focus:border-[#2563EB]"
                />
              </div>
            </div>

            <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] overflow-hidden">
          {recentLoading ? (
            <div className="p-6 text-center text-xs text-slate-500">
              Loading recent evaluations...
            </div>
          ) : recentResults.length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500">
              No evaluations match the selected filters.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/70 text-slate-500">
                    <th className="py-2.5 px-4 font-medium">Interaction ID</th>
                    <th className="py-2.5 px-4 font-medium">Campaign</th>
                    <th className="py-2.5 px-4 font-medium">Outcome</th>
                    <th className="py-2.5 px-4 font-medium">Overall Score</th>
                    <th className="py-2.5 px-4 font-medium">Call Date</th>
                    <th className="py-2.5 px-4 font-medium">Evaluated At</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {recentResults.slice(0, 10).map((row) => (
                    <tr
                      key={row.interaction_id}
                      onClick={() => onInspectInteraction(row.interaction_id, row.agent_id)}
                      className="hover:bg-slate-50/80 cursor-pointer transition-colors"
                    >
                      <td className="py-2.5 px-4 font-mono text-slate-900">
                        {row.interaction_id}
                      </td>
                      <td className="py-2.5 px-4 text-slate-600 max-w-[200px] truncate">
                        {campaigns.find((c) => c.id === row.campaign_id)?.name ||
                          row.campaign_name ||
                          row.campaign_id ||
                          '—'}
                      </td>
                      <td className="py-2.5 px-4">
                        <div className="inline-flex items-center gap-1.5">
                          <DecisionBadge decision={row.decision} />
                          {reviewedIds?.has(row.interaction_id) && (
                            <span title="Human verified" className="inline-flex items-center">
                              <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                            </span>
                          )}
                        </div>
                      </td>
                      <td className="py-2.5 px-4 font-medium text-slate-800 tabular-nums">
                        {formatScore(row.overall_score)}
                      </td>
                      <td className="py-2.5 px-4 text-slate-500">
                        {formatDateTime(row.call_at || row.evaluated_at)}
                      </td>
                      <td className="py-2.5 px-4 text-slate-500">
                        {formatDateTime(row.evaluated_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Critical Guardrail Violations */}
      {summary.critical_guardrail_violations.length > 0 && (
        <div className="bg-white border border-slate-200 rounded-xl p-5 space-y-3">
          <h3 className="text-sm font-semibold text-slate-900">
            Critical Guardrail Violations ({summary.critical_guardrail_violations.length})
          </h3>
          <div className="space-y-2">
            {summary.critical_guardrail_violations.map((v) => (
              <div
                key={v.interaction_id}
                className="p-3 rounded-lg border border-red-200 bg-red-50/30 flex items-start justify-between gap-3 text-xs"
              >
                <div className="space-y-1">
                  <div className="flex items-center gap-2">
                    <SeverityBadge severity="critical" />
                    <span className="font-mono font-medium text-slate-900">{v.interaction_id}</span>
                  </div>
                  <p className="text-slate-700">{v.reason}</p>
                </div>
                <button
                  type="button"
                  onClick={() => onInspectInteraction(v.interaction_id, v.agent_id)}
                  className="text-[#2563EB] hover:underline font-medium shrink-0"
                >
                  Inspect →
                </button>
              </div>
            ))}
          </div>
        </div>
      )}
        </>
      )}
    </div>
  );
}
