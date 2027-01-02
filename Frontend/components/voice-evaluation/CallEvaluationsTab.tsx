'use client';

import React from 'react';
import { ArrowUpDown, CheckCircle2, ChevronLeft, ChevronRight, Search } from 'lucide-react';
import type {
  EvaluationDecision,
  InteractionEvaluationDetailResponse,
  InteractionEvaluationResult,
} from '@/lib/voice/evaluations-api';
import { CallEvaluationDetailPanel } from './CallEvaluationDetailPanel';
import {
  DecisionBadge,
  formatCampaignOptionLabel,
  formatDateTime,
  formatDuration,
  formatScore,
} from './eval-ui-helpers';

interface CallEvaluationsTabProps {
  items: InteractionEvaluationResult[];
  total: number;
  page: number;
  totalPages: number;
  loading: boolean;
  error: string | null;
  agents: Array<{ id: string; name: string }>;
  campaigns: Array<{ id: string; name: string; status?: string }>;
  agentFilter: string;
  campaignFilter: string;
  decisionFilter: string;
  searchQuery: string;
  sortBy: string;
  sortDir: 'asc' | 'desc';
  selectedIds: string[];
  activeInteractionId: string | null;
  detail: InteractionEvaluationDetailResponse | null;
  detailLoading: boolean;
  detailError: string | null;
  reEvaluating: boolean;
  reviewedIds?: Set<string>;
  onAddReview?: (item: InteractionEvaluationResult) => void;
  onAgentFilterChange: (val: string) => void;
  onCampaignFilterChange: (val: string) => void;
  onDecisionFilterChange: (val: string) => void;
  onSearchChange: (val: string) => void;
  onSortChange: (col: string) => void;
  onPageChange: (nextPage: number) => void;
  onToggleSelect: (id: string) => void;
  onToggleSelectAll: () => void;
  onSelectRow: (item: InteractionEvaluationResult) => void;
  onCloseDetail: () => void;
  onReEvaluate: (item: InteractionEvaluationResult) => Promise<void>;
  onCalibrationSubmitted: () => void;
}

export function CallEvaluationsTab({
  items,
  total,
  page,
  totalPages,
  loading,
  error,
  agents,
  campaigns,
  agentFilter,
  campaignFilter,
  decisionFilter,
  searchQuery,
  sortBy,
  selectedIds,
  activeInteractionId,
  detail,
  detailLoading,
  detailError,
  reEvaluating,
  reviewedIds,
  onAddReview,
  onAgentFilterChange,
  onCampaignFilterChange,
  onDecisionFilterChange,
  onSearchChange,
  onSortChange,
  onPageChange,
  onToggleSelect,
  onToggleSelectAll,
  onSelectRow,
  onCloseDetail,
  onReEvaluate,
  onCalibrationSubmitted,
}: CallEvaluationsTabProps) {
  const allSelected = items.length > 0 && items.every((i) => selectedIds.includes(i.interaction_id));

  return (
    <div className="space-y-4">
      {/* Filter Bar */}
      <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] rounded-[16px] p-3.5 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="w-3.5 h-3.5 text-[#64748B] absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder="Search by Interaction ID, Name, or Phone..."
            className="w-full pl-8 pr-3 py-1.5 text-xs rounded-[10px] border border-[#E2E8F0] bg-white/90 text-[#0F172A] focus:outline-none focus:border-[#2563EB] transition-colors duration-200"
          />
        </div>

        <select
          value={campaignFilter}
          onChange={(e) => onCampaignFilterChange(e.target.value)}
          aria-label="Filter by campaign"
          className="rounded-[10px] border border-[#E2E8F0] px-3 py-1.5 text-xs bg-white/90 text-[#0F172A] focus:outline-none focus:border-[#2563EB] transition-colors duration-200"
        >
          <option value="all">All Campaigns</option>
          {campaigns.map((c) => (
            <option key={c.id} value={c.id}>
              {formatCampaignOptionLabel(c)}
            </option>
          ))}
        </select>

        <select
          value={decisionFilter}
          onChange={(e) => onDecisionFilterChange(e.target.value)}
          aria-label="Filter by outcome"
          className="rounded-md border border-slate-200 px-2.5 py-1.5 text-xs bg-white text-slate-700"
        >
          <option value="all">All Outcomes</option>
          {(['PASS', 'FAIL', 'REVIEW_REQUIRED', 'INCONCLUSIVE'] as EvaluationDecision[]).map((d) => (
            <option key={d} value={d}>
              {d}
            </option>
          ))}
        </select>
      </div>

      {/* Main Split: Table + Right-Side Detail Panel */}
      <div className="flex flex-col lg:flex-row items-start gap-4">
        <div className="flex-1 min-w-0 w-full bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] rounded-[16px] overflow-hidden">
          {error && (
            <div className="m-3 p-3 rounded-md bg-red-50 border border-red-200 text-xs text-red-700">
              {error}
            </div>
          )}

          <div className="overflow-x-hidden">
            <table className="w-full table-fixed text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/70 text-slate-500 font-medium">
                  <th className="py-2.5 px-3 w-9">
                    <input
                      type="checkbox"
                      checked={allSelected}
                      onChange={onToggleSelectAll}
                      aria-label="Select all visible interactions"
                      className="rounded border-slate-300"
                    />
                  </th>
                  {activeInteractionId ? (
                    <>
                      <th className="py-2.5 px-3">Call / User</th>
                      <th className="py-2.5 px-3 w-24">
                        <button
                          type="button"
                          onClick={() => onSortChange('decision')}
                          className="inline-flex items-center gap-1 hover:text-slate-800"
                        >
                          Outcome <ArrowUpDown className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3 w-16 text-right">
                        <button
                          type="button"
                          onClick={() => onSortChange('score')}
                          className="inline-flex items-center gap-1 hover:text-slate-800"
                        >
                          Score <ArrowUpDown className="w-3 h-3" />
                        </button>
                      </th>
                    </>
                  ) : (
                    <>
                      <th className="py-2.5 px-3 w-[18%]">Interaction ID</th>
                      <th className="py-2.5 px-3 w-[13%]">User</th>
                      <th className="py-2.5 px-3 w-[18%]">Campaign</th>
                      <th className="py-2.5 px-3 w-[9%]">Duration</th>
                      <th className="py-2.5 px-3 w-[14%]">
                        <button
                          type="button"
                          onClick={() => onSortChange('evaluated_at')}
                          className="inline-flex items-center gap-1 hover:text-slate-800"
                        >
                          Evaluated At <ArrowUpDown className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3 w-[11%]">
                        <button
                          type="button"
                          onClick={() => onSortChange('decision')}
                          className="inline-flex items-center gap-1 hover:text-slate-800"
                        >
                          Outcome <ArrowUpDown className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3 w-[8%] text-right">
                        <button
                          type="button"
                          onClick={() => onSortChange('score')}
                          className="inline-flex items-center gap-1 hover:text-slate-800"
                        >
                          Score <ArrowUpDown className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 px-3 w-[9%] text-right">Review</th>
                    </>
                  )}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {loading && (
                  <tr>
                    <td colSpan={activeInteractionId ? 4 : 9} className="py-8 text-center text-slate-500">
                      Loading saved evaluations...
                    </td>
                  </tr>
                )}
                {!loading && items.length === 0 && (
                  <tr>
                    <td colSpan={activeInteractionId ? 4 : 9} className="py-10 text-center text-slate-500">
                      No evaluated calls match the current filters. Use &ldquo;Run Evaluation&rdquo; to evaluate completed calls.
                    </td>
                  </tr>
                )}
                {!loading &&
                  items.map((row) => {
                    const isActive = activeInteractionId === row.interaction_id;
                    const isChecked = selectedIds.includes(row.interaction_id);
                    const campaignLabel =
                      campaigns.find((c) => c.id === row.campaign_id)?.name ||
                      row.campaign_name ||
                      row.campaign_id ||
                      '—';
                    const shortId = row.interaction_id.includes('/')
                      ? row.interaction_id.split('/').pop()
                      : row.interaction_id;

                    return (
                      <tr
                        key={`${row.interaction_id}-${row.profile_version}`}
                        onClick={() => onSelectRow(row)}
                        className={`cursor-pointer transition-colors ${
                          isActive ? 'bg-blue-50/50' : 'hover:bg-slate-50/80'
                        }`}
                      >
                        <td
                          className="py-2.5 px-3"
                          onClick={(e) => {
                            e.stopPropagation();
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={isChecked}
                            onChange={() => onToggleSelect(row.interaction_id)}
                            aria-label={`Select ${row.interaction_id}`}
                            className="rounded border-slate-300"
                          />
                        </td>
                        {activeInteractionId ? (
                          <>
                            <td className="py-2.5 px-3 min-w-0">
                              <div className="flex items-center gap-2 min-w-0">
                                <span className="font-medium text-slate-900 truncate">
                                  {row.user_name || shortId}
                                </span>
                                {row.user_name && (
                                  <span className="font-mono text-[10px] text-slate-400 truncate">
                                    {shortId}
                                  </span>
                                )}
                              </div>
                              <div className="text-[11px] text-slate-500 truncate mt-0.5">
                                {campaignLabel} · {formatDuration(row.duration_seconds)} · {formatDateTime(row.evaluated_at)}
                              </div>
                            </td>
                            <td className="py-2.5 px-3">
                              <div className="inline-flex items-center gap-1">
                                <DecisionBadge decision={row.decision} />
                                {reviewedIds?.has(row.interaction_id) && (
                                  <span title="Human verified" className="inline-flex items-center">
                                    <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="py-2.5 px-3 text-right font-mono font-medium text-slate-900">
                              {formatScore(row.overall_score)}
                            </td>
                          </>
                        ) : (
                          <>
                            <td
                              title={row.interaction_id}
                              className="py-2.5 px-3 font-mono text-slate-800 truncate"
                            >
                              {shortId}
                            </td>
                            <td
                              title={row.user_name || undefined}
                              className="py-2.5 px-3 text-slate-800 font-medium truncate"
                            >
                              {row.user_name || '—'}
                            </td>
                            <td title={campaignLabel} className="py-2.5 px-3 text-slate-600 truncate">
                              {campaignLabel}
                            </td>
                            <td className="py-2.5 px-3 font-mono text-slate-600 whitespace-nowrap">
                              {formatDuration(row.duration_seconds)}
                            </td>
                            <td className="py-2.5 px-3 text-slate-500 truncate">
                              {formatDateTime(row.evaluated_at)}
                            </td>
                            <td className="py-2.5 px-3">
                              <div className="inline-flex items-center gap-1.5">
                                <DecisionBadge decision={row.decision} />
                                {reviewedIds?.has(row.interaction_id) && (
                                  <span title="Human verified" className="inline-flex items-center">
                                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="py-2.5 px-3 text-right font-mono font-medium text-slate-900">
                              {formatScore(row.overall_score)}
                            </td>
                            <td
                              className="py-2.5 px-3 text-right whitespace-nowrap"
                              onClick={(e) => e.stopPropagation()}
                            >
                              {onAddReview && (
                                <button
                                  type="button"
                                  onClick={() => onAddReview(row)}
                                  className="px-2.5 py-1 rounded-md border border-slate-200 bg-white hover:border-[#2563EB] hover:text-[#2563EB] text-[11px] font-medium text-slate-700 transition-colors"
                                >
                                  {reviewedIds?.has(row.interaction_id) ? 'Edit Review' : 'Add Review'}
                                </button>
                              )}
                            </td>
                          </>
                        )}
                      </tr>
                    );
                  })}
              </tbody>
            </table>
          </div>

          {/* Pagination */}
          <div className="px-4 py-2.5 border-t border-slate-200 bg-slate-50/50 flex items-center justify-between text-xs text-slate-600">
            <span>
              {total} total · Page {page} of {totalPages}
              {sortBy ? ` · Sorted by ${sortBy}` : ''}
            </span>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={page <= 1}
                onClick={() => onPageChange(page - 1)}
                className="p-1 rounded border border-slate-200 bg-white hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                disabled={page >= totalPages}
                onClick={() => onPageChange(page + 1)}
                className="p-1 rounded border border-slate-200 bg-white hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>
        </div>

        {(activeInteractionId || detailLoading) && (
          <CallEvaluationDetailPanel
            detail={detail}
            loading={detailLoading}
            error={detailError}
            reEvaluating={reEvaluating}
            isReviewed={Boolean(detail?.latest && reviewedIds?.has(detail.latest.interaction_id))}
            onAddReview={onAddReview}
            onClose={onCloseDetail}
            onReEvaluate={onReEvaluate}
            onCalibrationSubmitted={onCalibrationSubmitted}
          />
        )}
      </div>
    </div>
  );
}
