"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  ArrowDownUp,
  Download,
  Eye,
  FileText,
  Filter,
  Loader2,
  PhoneIncoming,
  PhoneOutgoing,
  RefreshCw,
  RotateCcw,
  Search,
  Volume2,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card';
import {
  fetchVoiceReportInteractionDetail,
  fetchVoiceReportInteractions,
  fetchVoiceReportSummary,
  type VoiceInteractionDetail,
  type VoiceInteractionItem,
  type VoiceInteractionsResponse,
  type VoiceReportSummaryResponse,
} from '@/lib/voice/reports-api';
import { downloadVoiceInteractionPdf } from '@/lib/voice/voice-report-pdf';

const PIE_COLORS = ['#2563eb', '#10b981', '#f59e0b', '#ef4444', '#8b5cf6', '#64748b'];

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return '—';
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${rem}s`;
}

function parseUtcAwareDate(ts: string): Date {
  const trimmed = ts.trim();
  if (/^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(trimmed)) {
    return new Date(`${trimmed.replace(' ', 'T')}Z`);
  }
  return new Date(trimmed);
}

function formatDateTime(ts: string | null | undefined): string {
  if (!ts) return '—';
  const d = parseUtcAwareDate(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function computeDelta(current: number, previous: number | null | undefined): string | null {
  if (previous === null || previous === undefined) return null;
  if (previous === 0) return current > 0 ? `+${current} vs prev` : null;
  const pct = Math.round(((current - previous) / previous) * 100);
  return `${pct >= 0 ? '+' : ''}${pct}% vs prev`;
}

function renderDynamicValue(val: unknown): string {
  if (val === null || val === undefined) return '—';
  if (typeof val === 'string') {
    const trimmed = val.trim();
    if ((trimmed.startsWith('{') && trimmed.endsWith('}')) || (trimmed.startsWith('[') && trimmed.endsWith(']'))) {
      try {
        return JSON.stringify(JSON.parse(trimmed), null, 2);
      } catch {
        return val;
      }
    }
    return val || '—';
  }
  if (typeof val === 'object') return JSON.stringify(val, null, 2);
  return String(val);
}

export default function VoiceAgentReports() {
  const defaultEnd = useMemo(() => new Date().toISOString().slice(0, 10), []);
  const defaultStart = useMemo(() => {
    const d = new Date();
    d.setDate(d.getDate() - 30);
    return d.toISOString().slice(0, 10);
  }, []);

  const [startDate, setStartDate] = useState<string>(defaultStart);
  const [endDate, setEndDate] = useState<string>(defaultEnd);
  const [agentId, setAgentId] = useState<string>('all');
  const [direction, setDirection] = useState<string>('all');
  const [campaignId, setCampaignId] = useState<string>('all');
  const [status, setStatus] = useState<string>('all');
  const [search, setSearch] = useState<string>('');
  const [sortBy, setSortBy] = useState<string>('created_at');
  const [sortDir, setSortDir] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState<number>(1);

  const [summary, setSummary] = useState<VoiceReportSummaryResponse | null>(null);
  const [interactions, setInteractions] = useState<VoiceInteractionsResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [detail, setDetail] = useState<VoiceInteractionDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<string | null>(null);
  const [downloadingId, setDownloadingId] = useState<string | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  const loadReports = useCallback(async () => {
    setLoading(true);
    setError(null);
    const baseFilters = {
      start_date: startDate ? `${startDate}T00:00:00Z` : undefined,
      end_date: endDate ? `${endDate}T23:59:59Z` : undefined,
      agent_id: agentId,
      direction,
      campaign_id: campaignId,
      status,
    };
    try {
      const [sumRes, listRes] = await Promise.all([
        fetchVoiceReportSummary(baseFilters),
        fetchVoiceReportInteractions({
          ...baseFilters,
          search,
          sort_by: sortBy,
          sort_dir: sortDir,
          page,
          page_size: 20,
        }),
      ]);
      setSummary(sumRes);
      setInteractions(listRes);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load Voice Agent Reports.');
    } finally {
      setLoading(false);
    }
  }, [agentId, campaignId, direction, endDate, page, search, sortBy, sortDir, startDate, status]);

  useEffect(() => {
    void loadReports();
  }, [loadReports]);

  const resetFilters = () => {
    setStartDate(defaultStart);
    setEndDate(defaultEnd);
    setAgentId('all');
    setDirection('all');
    setCampaignId('all');
    setStatus('all');
    setSearch('');
    setPage(1);
  };

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortDir((d) => (d === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortBy(col);
      setSortDir('desc');
    }
    setPage(1);
  };

  const openDetail = async (item: VoiceInteractionItem) => {
    setDetailLoading(true);
    setDetailError(null);
    try {
      const d = await fetchVoiceReportInteractionDetail(item.id);
      setDetail(d);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Unable to load interaction details.');
    } finally {
      setDetailLoading(false);
    }
  };

  const handleDownloadPdf = async (item: VoiceInteractionItem) => {
    if (!item.has_summary || downloadingId) return;
    setDownloadingId(item.id);
    setDownloadError(null);
    try {
      const d =
        detail && detail.id === item.id
          ? detail
          : await fetchVoiceReportInteractionDetail(item.id);
      downloadVoiceInteractionPdf(d, item.contact_label);
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : 'Failed to generate PDF report.');
    } finally {
      setDownloadingId(null);
    }
  };

  const exportCsv = () => {
    const rows = interactions?.items || [];
    if (!rows.length) return;
    const headers = [
      'Interaction ID',
      'Voice Agent',
      'Direction',
      'Contact',
      'Date/Time',
      'Duration (s)',
      'Status',
      'Outcome',
      'Campaign/Deployment',
      'Score',
    ];
    const escapeCell = (v: unknown) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const csvLines = [
      headers.map(escapeCell).join(','),
      ...rows.map((r) =>
        [
          r.interaction_id,
          r.agent_name,
          r.direction,
          r.contact_label,
          r.created_at || '',
          r.duration_seconds ?? '',
          r.status,
          r.outcome || '',
          r.campaign_name || r.deployment_id || '',
          r.evaluation_score ?? '',
        ]
          .map(escapeCell)
          .join(',')
      ),
    ];
    const blob = new Blob([csvLines.join('\n')], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `voice-agent-reports-${startDate}-to-${endDate}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const kpis = summary?.kpis;
  const prev = summary?.previous_kpis;

  return (
    <div className="space-y-8">
      {/* Filter Controls */}
      <Card className="rounded-2xl border border-slate-200 bg-white shadow-sm">
        <CardContent className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-3 mb-4">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
              <Filter className="w-4 h-4 text-blue-600" />
              <span>Report Filters</span>
            </div>
            <div className="flex items-center gap-2">
              <Button variant="outline" size="sm" onClick={resetFilters} className="gap-1.5 rounded-xl">
                <RotateCcw className="w-3.5 h-3.5" />
                Reset
              </Button>
              <Button variant="outline" size="sm" onClick={() => void loadReports()} className="gap-1.5 rounded-xl">
                <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
                Refresh
              </Button>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Start Date</label>
              <input
                type="date"
                value={startDate}
                onChange={(e) => {
                  setStartDate(e.target.value);
                  setPage(1);
                }}
                className="w-full h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">End Date</label>
              <input
                type="date"
                value={endDate}
                onChange={(e) => {
                  setEndDate(e.target.value);
                  setPage(1);
                }}
                className="w-full h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Voice Agent</label>
              <select
                value={agentId}
                onChange={(e) => {
                  setAgentId(e.target.value);
                  setPage(1);
                }}
                className="w-full h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              >
                <option value="all">All Agents</option>
                {(summary?.filter_options.agents || []).map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Direction</label>
              <select
                value={direction}
                onChange={(e) => {
                  setDirection(e.target.value);
                  setPage(1);
                }}
                className="w-full h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              >
                <option value="all">Inbound & Outbound</option>
                <option value="outbound">Outbound</option>
                <option value="inbound">Inbound</option>
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Campaign / Deployment</label>
              <select
                value={campaignId}
                onChange={(e) => {
                  setCampaignId(e.target.value);
                  setPage(1);
                }}
                className="w-full h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              >
                <option value="all">All Campaigns</option>
                {(summary?.filter_options.campaigns || []).map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-500 mb-1">Call Status</label>
              <select
                value={status}
                onChange={(e) => {
                  setStatus(e.target.value);
                  setPage(1);
                }}
                className="w-full h-9 rounded-lg border border-slate-200 bg-white px-2.5 text-xs text-slate-800"
              >
                <option value="all">All Statuses</option>
                <option value="completed">Completed</option>
                <option value="partial">Partial</option>
                <option value="failed">Failed</option>
                <option value="queued">Queued</option>
                <option value="connected">Connected</option>
                <option value="no_answer">No Answer</option>
                <option value="busy">Busy</option>
              </select>
            </div>
          </div>
        </CardContent>
      </Card>

      {error && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
          <Button size="sm" variant="outline" onClick={() => void loadReports()}>
            Retry
          </Button>
        </div>
      )}

      {downloadError && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{downloadError}</span>
          </div>
          <Button size="sm" variant="ghost" onClick={() => setDownloadError(null)}>
            <X className="w-4 h-4" />
          </Button>
        </div>
      )}

      {/* Individual Voice Agent Reports */}
      <Card className="rounded-2xl border border-violet-200/80 bg-white shadow-sm">
        <CardHeader className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <CardTitle className="text-base text-slate-900">Individual Voice Agent Reports</CardTitle>
            <CardDescription>
              {interactions ? `${interactions.total} individual interaction(s) matching current filters` : 'Loading interactions...'}
            </CardDescription>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={search}
                onChange={(e) => {
                  setSearch(e.target.value);
                  setPage(1);
                }}
                placeholder="Search interaction, agent, outcome..."
                className="h-9 pl-8 pr-3 rounded-lg border border-slate-200 text-xs w-64 focus:outline-none focus:ring-2 focus:ring-violet-500/20 focus:border-violet-400"
              />
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={exportCsv}
              disabled={!interactions?.items?.length}
              className="gap-1.5 rounded-lg border-emerald-200 bg-emerald-50/70 text-emerald-700 hover:bg-emerald-100 hover:text-emerald-800"
            >
              <Download className="w-3.5 h-3.5" />
              Export CSV
            </Button>
          </div>
        </CardHeader>
        <CardContent>
          {loading && !interactions ? (
            <div className="py-12 flex items-center justify-center gap-2 text-sm text-slate-500">
              <Loader2 className="w-4 h-4 animate-spin" />
              Loading individual voice agent reports...
            </div>
          ) : (interactions?.items || []).length === 0 ? (
            <div className="py-12 text-center text-sm text-slate-500">
              No individual voice agent interactions found for the selected filters.
            </div>
          ) : (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead className="border-b border-violet-100 bg-violet-50/50 text-slate-600 uppercase">
                    <tr>
                      <th className="py-2.5 pr-3">User Name</th>
                      <th className="py-2.5 pr-3">Masked Phone Number</th>
                      <th className="py-2.5 pr-3">Voice Agent</th>
                      <th className="py-2.5 pr-3">Direction</th>
                      <th className="py-2.5 pr-3">
                        <button
                          type="button"
                          onClick={() => toggleSort('created_at')}
                          className="inline-flex items-center gap-1 hover:text-slate-900"
                        >
                          Interaction Date <ArrowDownUp className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 pr-3">
                        <button
                          type="button"
                          onClick={() => toggleSort('duration_seconds')}
                          className="inline-flex items-center gap-1 hover:text-slate-900"
                        >
                          Duration <ArrowDownUp className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 pr-3">
                        <button
                          type="button"
                          onClick={() => toggleSort('status')}
                          className="inline-flex items-center gap-1 hover:text-slate-900"
                        >
                          Call Status <ArrowDownUp className="w-3 h-3" />
                        </button>
                      </th>
                      <th className="py-2.5 pr-3">Gemini Report Status</th>
                      <th className="py-2.5 text-right">Actions</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {(interactions?.items || []).map((row) => (
                      <tr key={row.id} className="hover:bg-violet-50/30 transition-colors">
                        <td className="py-3 pr-3 font-medium text-slate-900">
                          {row.user_name || (row.contact_label && !row.contact_label.includes('*') ? row.contact_label : 'Authorized User')}
                        </td>
                        <td className="py-3 pr-3 font-mono text-slate-700">
                          {row.masked_phone || (row.contact_label?.includes('*') ? row.contact_label : '****')}
                        </td>
                        <td className="py-3 pr-3 font-medium text-slate-800">{row.agent_name}</td>
                        <td className="py-3 pr-3">
                          <span className="inline-flex items-center gap-1 capitalize text-slate-700">
                            {row.direction === 'inbound' ? (
                              <PhoneIncoming className="w-3 h-3 text-purple-600" />
                            ) : (
                              <PhoneOutgoing className="w-3 h-3 text-blue-600" />
                            )}
                            {row.direction}
                          </span>
                        </td>
                        <td className="py-3 pr-3 text-slate-600 whitespace-nowrap">{formatDateTime(row.created_at)}</td>
                        <td className="py-3 pr-3">{formatDuration(row.duration_seconds)}</td>
                        <td className="py-3 pr-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-medium capitalize ${
                              row.status === 'completed'
                                ? 'bg-emerald-50 text-emerald-700'
                                : row.status === 'failed'
                                ? 'bg-rose-50 text-rose-700'
                                : 'bg-slate-100 text-slate-700'
                            }`}
                          >
                            {row.status}
                          </span>
                        </td>
                        <td className="py-3 pr-3">
                          <span
                            className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                              row.has_summary
                                ? 'bg-blue-50 text-blue-700'
                                : 'bg-slate-100 text-slate-600'
                            }`}
                          >
                            {row.gemini_report_status || (row.has_summary ? 'Generated' : 'Not Generated')}
                          </span>
                        </td>
                        <td className="py-3 text-right">
                          <div className="inline-flex items-center justify-end gap-2">
                            <Button
                              size="sm"
                              onClick={() => void openDetail(row)}
                              className="h-8 px-3 text-xs gap-1.5 rounded-lg bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-700 hover:to-purple-700 text-white shadow-sm"
                            >
                              <Eye className="w-3.5 h-3.5" />
                              View Full Report
                            </Button>
                            <Button
                              size="sm"
                              variant="outline"
                              disabled={!row.has_summary || downloadingId === row.id}
                              title={!row.has_summary ? 'Report not generated yet' : 'Download PDF report'}
                              onClick={() => void handleDownloadPdf(row)}
                              className="h-8 px-3 text-xs gap-1.5 rounded-lg bg-violet-50/70 hover:bg-violet-100 text-violet-700 border border-violet-200 disabled:opacity-50"
                            >
                              {downloadingId === row.id ? (
                                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                              ) : (
                                <Download className="w-3.5 h-3.5" />
                              )}
                              Download PDF
                            </Button>
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Pagination */}
              {interactions && interactions.total_pages > 1 && (
                <div className="mt-4 flex items-center justify-between text-xs text-slate-600">
                  <span>
                    Page {interactions.page} of {interactions.total_pages}
                  </span>
                  <div className="flex items-center gap-2">
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={interactions.page <= 1}
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                    >
                      Previous
                    </Button>
                    <Button
                      size="sm"
                      variant="outline"
                      disabled={interactions.page >= interactions.total_pages}
                      onClick={() => setPage((p) => p + 1)}
                    >
                      Next
                    </Button>
                  </div>
                </div>
              )}
            </>
          )}
        </CardContent>
      </Card>

      {/* E. Interaction Detail Modal */}
      {(detail || detailLoading || detailError) && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-xl max-w-3xl w-full max-h-[90vh] overflow-y-auto p-6 space-y-6">
            <div className="flex items-center justify-between border-b border-slate-100 pb-4">
              <div>
                <h2 className="text-lg font-bold text-slate-900">Interaction Report Detail</h2>
              </div>
              <div className="flex items-center gap-2">
                {detail && (
                  <Button
                    size="sm"
                    onClick={() => downloadVoiceInteractionPdf(detail)}
                    className="h-8 px-3 text-xs gap-1.5 rounded-lg bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-700 hover:to-purple-700 text-white shadow-sm"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Download PDF
                  </Button>
                )}
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => {
                    setDetail(null);
                    setDetailError(null);
                  }}
                >
                  <X className="w-4 h-4" />
                </Button>
              </div>
            </div>

            {detailLoading ? (
              <div className="py-12 flex items-center justify-center gap-2 text-sm text-slate-500">
                <Loader2 className="w-4 h-4 animate-spin text-violet-600" />
                Loading interaction details...
              </div>
            ) : detailError ? (
              <div className="rounded-xl bg-rose-50 border border-rose-200 p-4 text-sm text-rose-800">{detailError}</div>
            ) : detail ? (
              <div className="space-y-5 text-xs">
                {/* 1. Call Information */}
                <section className="rounded-xl bg-blue-50/40 border border-blue-200/80 p-4 space-y-2.5">
                  <div className="font-semibold text-blue-950 text-sm">1. Call Information</div>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-slate-700">
                    <div><span className="text-slate-500">Direction: </span><span className="capitalize font-medium text-blue-700">{detail.direction}</span></div>
                    <div><span className="text-slate-500">Date/Time: </span>{formatDateTime(detail.created_at)}</div>
                    <div><span className="text-slate-500">Duration: </span><span className="font-medium text-slate-900">{formatDuration(detail.duration_seconds)}</span></div>
                    <div>
                      <span className="text-slate-500">Status: </span>
                      <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold capitalize bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {detail.status}
                      </span>
                    </div>
                    <div><span className="text-slate-500">Campaign/Deployment: </span><span className="font-medium text-slate-900">{detail.campaign_name || detail.deployment_id || '—'}</span></div>
                  </div>
                </section>

                {/* 2. Call Summary */}
                <section className="rounded-xl border border-emerald-200/80 bg-emerald-50/20 p-4 space-y-2.5">
                  <div className="font-semibold text-slate-900 text-sm flex items-center gap-2">
                    <span className="w-6 h-6 rounded-md bg-emerald-100 text-emerald-700 flex items-center justify-center">
                      <FileText className="w-3.5 h-3.5" />
                    </span>
                    2. Call Summary
                  </div>
                  <div>
                    <span className="text-slate-500">Outcome: </span>
                    <span className="inline-flex px-2 py-0.5 rounded-full text-[11px] font-medium capitalize bg-emerald-50 text-emerald-700 border border-emerald-200">
                      {detail.outcome || '—'}
                    </span>
                  </div>
                  {detail.failure_reason && (
                    <div className="text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-1.5"><span className="font-medium">Failure Reason: </span>{detail.failure_reason}</div>
                  )}
                  <p className="text-slate-700 leading-relaxed">
                    {detail.summary || 'No AI-generated summary recorded for this interaction.'}
                  </p>
                </section>

                {/* 3. Conversation / Transcript */}
                <section className="rounded-xl border border-purple-200/80 p-4 space-y-2.5">
                  <div className="font-semibold text-slate-900 text-sm">3. Conversation / Transcript</div>
                  {detail.transcript_turns.length === 0 ? (
                    <p className="text-slate-500">Transcript not available.</p>
                  ) : (
                    <div className="max-h-60 overflow-y-auto space-y-2 bg-slate-50/80 border border-slate-200/70 rounded-lg p-3">
                      {detail.transcript_turns.map((t, idx) => {
                        const isAgent = t.speaker.toLowerCase().includes('agent') || t.speaker.toLowerCase().includes('ai') || t.speaker.toLowerCase().includes('bot');
                        return (
                          <div key={idx} className="leading-relaxed">
                            <span className={`font-semibold capitalize ${isAgent ? 'text-violet-700' : 'text-emerald-700'}`}>
                              {t.speaker}:{' '}
                            </span>
                            <span className="text-slate-700">{t.text}</span>
                          </div>
                        );
                      })}
                    </div>
                  )}
                </section>

                {/* 4. Audio Recording */}
                <section className="rounded-xl border border-indigo-200/80 bg-indigo-50/25 p-4 space-y-2">
                  <div className="font-semibold text-slate-900 text-sm flex items-center gap-2">
                    <span className="w-6 h-6 rounded-md bg-indigo-100 text-indigo-700 flex items-center justify-center">
                      <Volume2 className="w-3.5 h-3.5" />
                    </span>
                    4. Audio Recording
                  </div>
                  {detail.recording_signed_url ? (
                    <audio controls src={detail.recording_signed_url} className="w-full" />
                  ) : (
                    <p className="text-slate-500">Recording unavailable or expired.</p>
                  )}
                </section>

                {/* 5. Output Variables */}
                <section className="rounded-xl border border-violet-200/80 p-4 space-y-2.5">
                  <div className="font-semibold text-slate-900 text-sm">5. Output Variables</div>
                  {Object.keys(detail.output_variables || {}).length === 0 ? (
                    <p className="text-slate-500">No extracted output variables.</p>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      {Object.entries(detail.output_variables).map(([k, v]) => (
                        <div key={k} className="rounded-lg bg-violet-50/40 border border-violet-200/60 p-2.5">
                          <div className="text-[11px] font-semibold text-violet-700">{k}</div>
                          <pre className="text-xs text-slate-800 whitespace-pre-wrap break-words mt-0.5 font-sans">
                            {renderDynamicValue(v)}
                          </pre>
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                {/* 6. Evaluation / Performance */}
                {detail.evaluation && (
                  <section className="rounded-xl border border-amber-200/80 bg-amber-50/30 p-4 space-y-2">
                    <div className="font-semibold text-slate-900 text-sm">6. Evaluation / Performance</div>
                    {detail.evaluation.score !== null && (
                      <div>
                        <span className="text-slate-500">Score: </span>
                        <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800 border border-amber-200">
                          {detail.evaluation.score}
                        </span>
                      </div>
                    )}
                    {detail.evaluation.feedback && <p className="text-slate-700">{detail.evaluation.feedback}</p>}
                  </section>
                )}
              </div>
            ) : null}
          </div>
        </div>
      )}
    </div>
  );
}
