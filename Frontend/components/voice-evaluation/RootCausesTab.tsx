'use client';

import React, { useMemo, useState } from 'react';
import { ArrowUpRight } from 'lucide-react';
import type {
  EvaluationSummaryResponse,
  FailureFinding,
  InteractionEvaluationResult,
  Severity,
} from '@/lib/voice/evaluations-api';
import { formatCampaignOptionLabel, formatMetricName, SeverityBadge } from './eval-ui-helpers';

interface RootCausesTabProps {
  summary: EvaluationSummaryResponse | null;
  results: InteractionEvaluationResult[];
  loading: boolean;
  campaigns: Array<{ id: string; name: string; status?: string }>;
  campaignFilter: string;
  onCampaignFilterChange: (val: string) => void;
  onInspectInteraction: (interactionId: string) => void;
}

interface GroupedInteractionRow {
  interactionId: string;
  agentLabel: string;
  campaignLabel: string;
  findings: FailureFinding[];
}

function formatSubcategoryTitle(sub: string): string {
  const cleaned = sub.replace(/_/g, ' ').trim();
  if (!cleaned) return 'Failure finding';
  return cleaned.charAt(0).toUpperCase() + cleaned.slice(1);
}

function formatCategoryLabel(cat: string): string {
  return cat
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function formatUniqueInteractionId(id: string): string {
  return id.includes('/') ? id.split('/').pop() || id : id;
}

export function RootCausesTab({
  summary,
  results,
  loading,
  campaigns,
  campaignFilter,
  onCampaignFilterChange,
  onInspectInteraction,
}: RootCausesTabProps) {
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [severityFilter, setSeverityFilter] = useState<string>('all');

  const campaignNameById = useMemo(() => {
    const map = new Map<string, string>();
    for (const c of campaigns) {
      map.set(c.id, c.name);
    }
    return map;
  }, [campaigns]);

  // Flatten findings for KPI / category counts, deduplicating by interaction + finding_id
  const allFindings = useMemo(() => {
    const seen = new Set<string>();
    const list: Array<{
      finding: FailureFinding;
      interactionId: string;
      agentLabel: string;
      campaignLabel: string;
    }> = [];

    for (const r of results) {
      const agentLabel = r.agent_name || r.agent_id || 'Unknown';
      const campaignLabel =
        (r.campaign_id ? campaignNameById.get(r.campaign_id) : undefined) ||
        r.campaign_name ||
        r.campaign_id ||
        '—';
      for (const f of r.findings || []) {
        if (f.failure_subcategory === 'invalid_output_variable_type') continue;
        const dedupKey = `${r.interaction_id}::${f.finding_id}`;
        if (seen.has(dedupKey)) continue;
        seen.add(dedupKey);
        list.push({
          finding: f,
          interactionId: r.interaction_id,
          agentLabel,
          campaignLabel,
        });
      }
    }
    return list;
  }, [results]);

  const categories = useMemo(() => {
    const set = new Set<string>();
    for (const item of allFindings) {
      if (item.finding.failure_category) {
        set.add(item.finding.failure_category);
      }
    }
    return Array.from(set).sort();
  }, [allFindings]);

  // Group findings into 1 row per unique interactionId
  const groupedRows = useMemo<GroupedInteractionRow[]>(() => {
    const map = new Map<string, GroupedInteractionRow>();

    for (const item of allFindings) {
      if (categoryFilter !== 'all' && item.finding.failure_category !== categoryFilter) {
        continue;
      }
      if (severityFilter !== 'all' && item.finding.severity !== severityFilter) {
        continue;
      }

      const existing = map.get(item.interactionId);
      if (existing) {
        existing.findings.push(item.finding);
      } else {
        map.set(item.interactionId, {
          interactionId: item.interactionId,
          agentLabel: item.agentLabel,
          campaignLabel: item.campaignLabel,
          findings: [item.finding],
        });
      }
    }

    return Array.from(map.values());
  }, [allFindings, categoryFilter, severityFilter]);

  const criticalCount = useMemo(
    () => allFindings.filter((item) => item.finding.severity === 'critical').length,
    [allFindings]
  );

  const affectedCampaigns = useMemo(() => {
    const set = new Set<string>();
    for (const item of allFindings) {
      if (item.campaignLabel && item.campaignLabel !== '—') {
        set.add(item.campaignLabel);
      }
    }
    return Array.from(set);
  }, [allFindings]);

  const categorySummaryRows = useMemo(() => {
    const countsByMetric = new Map<string, number>();
    for (const item of allFindings) {
      const key = item.finding.metric_name || item.finding.failure_category;
      countsByMetric.set(key, (countsByMetric.get(key) || 0) + 1);
    }

    const metricKeys = Object.keys(summary?.metric_performance || {});
    const defaultKeys =
      metricKeys.length > 0
        ? metricKeys
        : [
            'guardrail_compliance',
            'conversation_flow',
            'question_coverage',
            'response_handling',
            'summary_accuracy',
            'background_noise',
          ];

    const mergedKeys = Array.from(new Set([...Array.from(countsByMetric.keys()), ...defaultKeys]));
    return mergedKeys.map((key) => ({
      key,
      label: formatMetricName(key),
      count: countsByMetric.get(key) || 0,
    }));
  }, [allFindings, summary]);

  if (loading) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-8 text-center text-sm text-slate-500">
        Loading root-cause analysis...
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* 3 KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">Documented Failures</div>
          <div className="text-2xl font-bold text-[#0F172A] mt-1.5 tabular-nums">
            {allFindings.length}
          </div>
          <div className="text-xs text-[#64748B] mt-1.5">From detailed call evaluations</div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">Critical Severity</div>
          <div
            className={`text-2xl font-bold mt-1.5 tabular-nums ${
              criticalCount > 0 ? 'text-red-600' : 'text-[#0F172A]'
            }`}
          >
            {criticalCount}
          </div>
          <div className="text-xs text-[#64748B] mt-1.5">
            {criticalCount > 0 ? 'Requires prompt guardrail update' : 'No critical findings'}
          </div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">Affected Campaigns</div>
          <div className="text-2xl font-bold text-[#0F172A] mt-1.5 tabular-nums">
            {affectedCampaigns.length}
          </div>
          <div className="text-xs text-[#64748B] mt-1.5 truncate">
            {affectedCampaigns.length > 0 ? affectedCampaigns.join(', ') : 'No affected campaigns'}
          </div>
        </div>
      </div>

      {/* Recurring Failures */}
      <div className="space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold text-slate-900">Recurring Failures</h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Failure findings, affected campaigns, and corrective actions
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <select
              value={campaignFilter}
              onChange={(e) => onCampaignFilterChange(e.target.value)}
              aria-label="Filter by campaign"
              className="rounded-[10px] border border-[#E2E8F0] px-3 py-1.5 text-xs bg-white/90 text-[#0F172A] focus:outline-none focus:border-[#2563EB]"
            >
              <option value="all">All Campaigns</option>
              {campaigns.map((c) => (
                <option key={c.id} value={c.id}>
                  {formatCampaignOptionLabel(c)}
                </option>
              ))}
            </select>

            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              aria-label="Filter by category"
              className="rounded-[10px] border border-[#E2E8F0] px-3 py-1.5 text-xs bg-white/90 text-[#0F172A] focus:outline-none focus:border-[#2563EB]"
            >
              <option value="all">All Categories</option>
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {formatCategoryLabel(cat)}
                </option>
              ))}
            </select>

            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              aria-label="Filter by severity"
              className="rounded-lg border border-slate-200 px-3 py-1.5 text-xs bg-white text-slate-700 focus:outline-none focus:border-[#2563EB]"
            >
              <option value="all">All Severities</option>
              {(['critical', 'high', 'medium', 'low'] as Severity[]).map((sev) => (
                <option key={sev} value={sev}>
                  {sev.charAt(0).toUpperCase() + sev.slice(1)}
                </option>
              ))}
            </select>
          </div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] overflow-hidden">
          {groupedRows.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              No failure findings match the selected filters.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/70 text-slate-500">
                    <th className="py-2.5 px-4 font-medium">Finding</th>
                    <th className="py-2.5 px-4 font-medium">Category</th>
                    <th className="py-2.5 px-4 font-medium">Severity</th>
                    <th className="py-2.5 px-4 font-medium">Campaign</th>
                    <th className="py-2.5 px-4 font-medium text-right">Interaction</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {groupedRows.map((row) => {
                    const hasMultiple = row.findings.length > 1;
                    return (
                      <tr
                        key={row.interactionId}
                        className="hover:bg-slate-50/60 transition-colors align-top"
                      >
                        <td className="py-3.5 px-4 max-w-md space-y-2.5">
                          {row.findings.map((f, idx) => (
                            <div key={f.finding_id || idx}>
                              <div className="font-semibold text-slate-900">
                                {hasMultiple ? `${idx + 1}) ` : ''}
                                {formatSubcategoryTitle(f.failure_subcategory)}
                              </div>
                              {f.recommended_action && (
                                <div className="text-slate-500 mt-0.5 leading-relaxed">
                                  Suggested action: {f.recommended_action}
                                </div>
                              )}
                            </div>
                          ))}
                        </td>
                        <td className="py-3.5 px-4 text-slate-700 whitespace-nowrap space-y-2">
                          {row.findings.map((f, idx) => (
                            <div key={f.finding_id || idx}>
                              {hasMultiple ? `${idx + 1}) ` : ''}
                              {formatCategoryLabel(f.failure_category)}
                            </div>
                          ))}
                        </td>
                        <td className="py-3.5 px-4 whitespace-nowrap space-y-2">
                          {row.findings.map((f, idx) => (
                            <div key={f.finding_id || idx} className="flex items-center gap-1.5 flex-nowrap">
                              {hasMultiple && (
                                <span className="text-slate-400 font-medium shrink-0">{idx + 1})</span>
                              )}
                              <SeverityBadge severity={f.severity} />
                            </div>
                          ))}
                        </td>
                        <td className="py-3.5 px-4 text-slate-700 whitespace-nowrap">
                          {row.campaignLabel}
                        </td>
                        <td className="py-3.5 px-4 text-right whitespace-nowrap">
                          <button
                            type="button"
                            title={row.interactionId}
                            onClick={() => onInspectInteraction(row.interactionId)}
                            className="inline-flex items-center gap-1 font-mono text-[#2563EB] hover:underline font-medium"
                          >
                            {formatUniqueInteractionId(row.interactionId)}
                            <ArrowUpRight className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>

      {/* Failure Categories */}
      <div className="space-y-3 pt-1">
        <h3 className="text-base font-semibold text-slate-900">Failure Categories</h3>
        <div className="divide-y divide-slate-200 border-t border-slate-200">
          {categorySummaryRows.map((row) => (
            <div key={row.key} className="py-3.5 flex items-center justify-between text-xs">
              <span className="font-medium text-slate-900">{row.label}</span>
              <span className="text-slate-500">
                {row.count > 0
                  ? `Active finding (${row.count} documented)`
                  : 'Monitored across calls'}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
