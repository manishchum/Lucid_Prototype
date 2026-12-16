"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Building2,
  FileText,
  PhoneOutgoing,
  RefreshCw,
  Volume2,
  X,
} from 'lucide-react';
import { fetchWithAuth } from '@/lib/fetch-with-auth';
import {
  fetchAvailableCompanies,
  type CompanyOption,
} from '@/lib/voice/access-api';
import {
  fetchExperienceCallLogs,
  type ExperienceCallLogItem,
} from '@/lib/voice/experience-api';
import {
  fetchOutboundCampaigns,
  getAgentTranscript,
  listAgentInteractions,
} from '@/lib/voice/outbound-api';
import type { OutboundCampaignSummary } from '@/types/outbound-campaigns';

const API_BASE = (process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');

interface NormalizedCallLogRow {
  id: string;
  campaignId: string;
  campaignName: string;
  agentId: string;
  interactionId: string | null;
  attemptedAt: string | null;
  endTime: string | null;
  language: string;
  messageCount: number | string;
  avgAgentLatency: string;
  avgUserLatency: string;
  userContact: string;
  status: string;
  connected: boolean;
  raw: Record<string, unknown>;
}

function formatDateTime(ts: string | null | undefined): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function formatLatency(val: unknown): string {
  if (val === null || val === undefined || val === '') return '—';
  const num = Number(val);
  if (Number.isNaN(num)) return String(val);
  return num > 20 ? `${(num / 1000).toFixed(2)}s` : `${num.toFixed(2)}s`;
}

function pickFirst(obj: Record<string, unknown>, keys: string[]): unknown {
  for (const k of keys) {
    const val = obj[k];
    if (val !== undefined && val !== null && val !== '') return val;
  }
  return undefined;
}

function pickNested(
  item: Record<string, unknown>,
  containers: string[],
  keys: string[]
): unknown {
  const direct = pickFirst(item, keys);
  if (direct !== undefined) return direct;
  for (const c of containers) {
    const sub = item[c];
    if (sub && typeof sub === 'object' && !Array.isArray(sub)) {
      const found = pickFirst(sub as Record<string, unknown>, keys);
      if (found !== undefined) return found;
    }
  }
  return undefined;
}

function toTimestampMs(ts: string | null | undefined): number {
  if (!ts) return 0;
  const ms = Date.parse(ts);
  return Number.isNaN(ms) ? 0 : ms;
}

function normalizeLiveInteraction(
  item: Record<string, unknown>,
  campaignId: string,
  campaignName: string,
  agentId: string,
  idx: number
): NormalizedCallLogRow {
  const iid = String(
    pickFirst(item, ['interaction_id', 'id', 'call_id', 'attempt_id']) || `int-${idx}`
  );
  const status = String(
    pickFirst(item, ['status', 'call_status', 'interaction_status', 'state']) || 'completed'
  ).toLowerCase();
  const connected =
    typeof item.connected === 'boolean'
      ? item.connected
      : typeof item.is_connected === 'boolean'
        ? item.is_connected
        : ['completed', 'connected', 'answered', 'success'].includes(status);

  const containers = ['metrics', 'stats', 'analytics', 'summary', 'metadata', 'call_metadata', 'latency'];

  const attemptedAtRaw = pickNested(item, containers, [
    'attempted_at',
    'start_time',
    'start_datetime',
    'started_at',
    'created_at',
    'timestamp',
  ]);
  const attemptedAt = attemptedAtRaw ? String(attemptedAtRaw) : null;

  let endTimeRaw = pickNested(item, containers, [
    'end_time',
    'end_datetime',
    'ended_at',
    'interaction_end_time',
    'call_end_time',
    'completed_at',
  ]);
  if (!endTimeRaw && attemptedAt) {
    const dur = pickNested(item, containers, [
      'duration_seconds',
      'duration_sec',
      'call_duration_seconds',
      'duration',
    ]);
    const durNum = dur !== undefined ? Number(dur) : NaN;
    const startMs = toTimestampMs(attemptedAt);
    if (!Number.isNaN(durNum) && durNum > 0 && startMs > 0) {
      endTimeRaw = new Date(startMs + durNum * 1000).toISOString();
    }
  }
  const endTime = endTimeRaw ? String(endTimeRaw) : null;

  const languageRaw = pickNested(item, containers, [
    'language',
    'initial_language_name',
    'initial_language',
    'language_code',
    'detected_language',
    'primary_language',
  ]);

  let messageCountRaw = pickNested(item, containers, [
    'message_count',
    'total_messages',
    'messages_count',
    'num_messages',
    'turn_count',
    'turns_count',
    'total_turns',
  ]);
  if (messageCountRaw === undefined) {
    const arr =
      (Array.isArray(item.messages) && item.messages) ||
      (Array.isArray(item.turns) && item.turns) ||
      (Array.isArray(item.transcript) && item.transcript) ||
      null;
    if (arr) messageCountRaw = arr.length;
  }

  const avgAgentLatencyRaw = pickNested(item, containers, [
    'avg_agent_latency',
    'avg_agent_latency_ms',
    'agent_latency_avg',
    'avg_bot_latency',
    'avg_bot_latency_ms',
    'avg_llm_latency',
    'avg_llm_latency_ms',
  ]);

  const avgUserLatencyRaw = pickNested(item, containers, [
    'avg_user_latency',
    'avg_user_latency_ms',
    'user_latency_avg',
    'avg_human_latency',
    'avg_human_latency_ms',
  ]);

  const userContactRaw = pickNested(item, containers, [
    'user_contact',
    'user_phone_number',
    'phone_number',
    'to_number',
    'recipient_phone',
  ]);

  return {
    id: iid,
    campaignId,
    campaignName,
    agentId,
    interactionId: iid,
    attemptedAt,
    endTime,
    language: languageRaw ? String(languageRaw) : '—',
    messageCount:
      messageCountRaw !== undefined && !Number.isNaN(Number(messageCountRaw))
        ? Number(messageCountRaw)
        : '—',
    avgAgentLatency: formatLatency(avgAgentLatencyRaw),
    avgUserLatency: formatLatency(avgUserLatencyRaw),
    userContact: userContactRaw ? String(userContactRaw) : '—',
    status,
    connected,
    raw: item,
  };
}

export const VoiceCallLogsView: React.FC = () => {
  const [companies, setCompanies] = useState<CompanyOption[]>([]);
  const [selectedCompanyId, setSelectedCompanyId] = useState<string>('all');
  const [campaigns, setCampaigns] = useState<OutboundCampaignSummary[]>([]);
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>('');
  const [connectivityFilter, setConnectivityFilter] = useState<'all' | 'connected'>('all');

  const [rows, setRows] = useState<NormalizedCallLogRow[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Detail Drawer
  const [selectedRow, setSelectedRow] = useState<NormalizedCallLogRow | null>(null);
  const [transcript, setTranscript] = useState<Record<string, unknown> | null>(null);
  const [loadingTranscript, setLoadingTranscript] = useState<boolean>(false);
  const [recordingUrl, setRecordingUrl] = useState<string | null>(null);
  const [loadingRecording, setLoadingRecording] = useState<boolean>(false);

  const loadCampaigns = useCallback(async () => {
    try {
      const [res, companiesRes] = await Promise.all([
        fetchOutboundCampaigns({ limit: 100 }),
        fetchAvailableCompanies().catch(() => [] as CompanyOption[]),
      ]);
      const list = (res.items || []).filter((c) => Boolean(c.linked_agent?.id));
      setCampaigns(list);
      setCompanies(companiesRes);
      if (list.length > 0 && !selectedCampaignId) {
        setSelectedCampaignId(list[0].campaign_id);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load outbound campaigns');
    }
  }, [selectedCampaignId]);

  useEffect(() => {
    void loadCampaigns();
  }, [loadCampaigns]);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const companyLogs = await fetchExperienceCallLogs(selectedCompanyId);
      if (companyLogs.items && companyLogs.items.length > 0) {
        const mapped: NormalizedCallLogRow[] = companyLogs.items.map((lg: ExperienceCallLogItem, idx: number) => {
          const st = String(lg.status || 'completed').toLowerCase();
          return {
            id: lg.id || `log-${idx}`,
            campaignId: lg.campaign_id || '',
            campaignName: lg.campaign_name || lg.company_name || 'Outbound Campaign',
            agentId: lg.agent_id || '',
            interactionId: lg.interaction_id,
            attemptedAt: lg.attempted_at,
            endTime: lg.end_time,
            language: lg.language || '—',
            messageCount: lg.message_count ?? '—',
            avgAgentLatency: formatLatency(lg.avg_agent_latency),
            avgUserLatency: formatLatency(lg.avg_user_latency),
            userContact: lg.user_contact || '—',
            status: st,
            connected: ['completed', 'connected', 'answered', 'success'].includes(st),
            raw: lg.raw || {},
          };
        });
        mapped.sort((a, b) => {
          const ta = toTimestampMs(a.attemptedAt) || toTimestampMs(a.endTime);
          const tb = toTimestampMs(b.attemptedAt) || toTimestampMs(b.endTime);
          return tb - ta;
        });
        setRows(mapped);
        return;
      }

      if (!selectedCampaignId || selectedCompanyId !== 'all') {
        setRows([]);
        return;
      }
      const campaign = campaigns.find((c) => c.campaign_id === selectedCampaignId);
      const agentId = campaign?.linked_agent?.id;
      if (!campaign || !agentId) {
        setRows([]);
        return;
      }
      const res = await listAgentInteractions(agentId);
      const items = (res.items || res.interactions || []) as Array<Record<string, unknown>>;
      const normalized = items.map((item, idx) =>
        normalizeLiveInteraction(item, campaign.campaign_id, campaign.name, agentId, idx)
      );
      normalized.sort((a, b) => {
        const ta = toTimestampMs(a.attemptedAt) || toTimestampMs(a.endTime);
        const tb = toTimestampMs(b.attemptedAt) || toTimestampMs(b.endTime);
        return tb - ta;
      });
      setRows(normalized);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load call logs');
      setRows([]);
    } finally {
      setLoading(false);
    }
  }, [campaigns, selectedCampaignId, selectedCompanyId]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  useEffect(() => {
    return () => {
      if (recordingUrl) URL.revokeObjectURL(recordingUrl);
    };
  }, [recordingUrl]);

  const filteredRows = useMemo(() => {
    if (connectivityFilter === 'connected') {
      return rows.filter((r) => r.connected);
    }
    return rows;
  }, [connectivityFilter, rows]);

  const openDetail = async (row: NormalizedCallLogRow) => {
    setSelectedRow(row);
    setTranscript(null);
    if (recordingUrl) {
      URL.revokeObjectURL(recordingUrl);
      setRecordingUrl(null);
    }
    if (!row.interactionId) return;

    setLoadingTranscript(true);
    try {
      const tr = await getAgentTranscript(row.agentId, row.interactionId);
      setTranscript(tr);
      const trTurns =
        (Array.isArray(tr?.transcript) && tr.transcript) ||
        (Array.isArray(tr?.messages) && tr.messages) ||
        (Array.isArray(tr?.turns) && tr.turns) ||
        null;
      if (trTurns && row.messageCount === '—') {
        const count = trTurns.length;
        setRows((prev) =>
          prev.map((r) => (r.id === row.id ? { ...r, messageCount: count } : r))
        );
        setSelectedRow((prev) => (prev && prev.id === row.id ? { ...prev, messageCount: count } : prev));
      }
    } catch {
      setTranscript(null);
    } finally {
      setLoadingTranscript(false);
    }
  };

  const handleLoadRecording = async () => {
    if (!selectedRow?.interactionId) return;
    setLoadingRecording(true);
    try {
      const res = await fetchWithAuth(
        `${API_BASE}/api/voice/operations/agents/${encodeURIComponent(
          selectedRow.agentId
        )}/recordings/${encodeURIComponent(selectedRow.interactionId)}`
      );
      if (!res.ok) throw new Error('Recording not available');
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      setRecordingUrl(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Recording unavailable');
    } finally {
      setLoadingRecording(false);
    }
  };

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-5">
      {/* Header + Campaign Selector */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-lg font-semibold text-slate-900">Call Logs</h1>
          <p className="text-xs text-slate-500">
            Live call interactions, transcripts, and recordings for outbound campaigns.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <div className="flex items-center gap-2 bg-white border border-slate-200 rounded-lg px-3 py-1.5">
            <Building2 className="w-4 h-4 text-blue-600" />
            <select
              value={selectedCompanyId}
              onChange={(e) => setSelectedCompanyId(e.target.value)}
              aria-label="Filter call logs by company"
              className="text-sm text-slate-800 bg-transparent focus:outline-none"
            >
              <option value="all">All Companies</option>
              {companies.map((co) => (
                <option key={co.company_id} value={co.company_id}>
                  {co.name}
                </option>
              ))}
            </select>
          </div>

          <div className="flex items-center gap-2 bg-white border border-slate-200 rounded-lg px-3 py-1.5">
            <PhoneOutgoing className="w-4 h-4 text-blue-600" />
            <select
              value={selectedCampaignId}
              onChange={(e) => setSelectedCampaignId(e.target.value)}
              className="text-sm text-slate-800 bg-transparent focus:outline-none"
            >
              {campaigns.length === 0 ? (
                <option value="">No outbound campaigns</option>
              ) : (
                campaigns.map((camp) => (
                  <option key={camp.campaign_id} value={camp.campaign_id}>
                    {camp.name}
                  </option>
                ))
              )}
            </select>
          </div>

          <div className="inline-flex rounded-full bg-slate-100 p-1 border border-slate-200">
            <button
              type="button"
              onClick={() => setConnectivityFilter('connected')}
              className={`px-3 py-1 text-xs font-medium rounded-full transition-colors ${
                connectivityFilter === 'connected' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              Connected
            </button>
            <button
              type="button"
              onClick={() => setConnectivityFilter('all')}
              className={`px-3 py-1 text-xs font-medium rounded-full transition-colors ${
                connectivityFilter === 'all' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600'
              }`}
            >
              All
            </button>
          </div>

          <button
            type="button"
            onClick={() => void loadLogs()}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">{error}</div>
      )}

      {/* Call Logs Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-slate-50 text-slate-500 font-medium">
              <tr>
                <th className="px-4 py-3 text-left">Attempted At</th>
                <th className="px-4 py-3 text-left">End Time</th>
                <th className="px-4 py-3 text-left">Language</th>
                <th className="px-4 py-3 text-left">Message Count</th>
                <th className="px-4 py-3 text-left">Avg Agent Latency</th>
                <th className="px-4 py-3 text-left">Avg User Latency</th>
                <th className="px-4 py-3 text-left">User Contact</th>
                <th className="px-4 py-3 text-left">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                    Loading call logs...
                  </td>
                </tr>
              ) : filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-slate-500">
                    No calls found for this campaign.
                  </td>
                </tr>
              ) : (
                filteredRows.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => void openDetail(row)}
                    className="hover:bg-slate-50 cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-3 text-slate-900 whitespace-nowrap">{formatDateTime(row.attemptedAt)}</td>
                    <td className="px-4 py-3 text-slate-700 whitespace-nowrap">{formatDateTime(row.endTime)}</td>
                    <td className="px-4 py-3 text-slate-700">{row.language}</td>
                    <td className="px-4 py-3 text-slate-700">{row.messageCount}</td>
                    <td className="px-4 py-3 text-slate-700 font-mono">{row.avgAgentLatency}</td>
                    <td className="px-4 py-3 text-slate-700 font-mono">{row.avgUserLatency}</td>
                    <td className="px-4 py-3 text-slate-700 font-mono">{row.userContact}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex px-2 py-0.5 rounded-full text-[10px] font-medium uppercase ${
                          row.connected
                            ? 'bg-emerald-50 text-emerald-700'
                            : 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        {row.status}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Call Detail Drawer */}
      {selectedRow && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 flex justify-end">
          <div className="w-full max-w-xl bg-white h-full shadow-xl flex flex-col">
            <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-semibold text-slate-900">
                  {selectedRow.campaignName} — Call Details
                </h2>
                <div className="text-xs text-slate-500 font-mono">{selectedRow.userContact}</div>
              </div>
              <button
                type="button"
                onClick={() => setSelectedRow(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 overflow-y-auto space-y-5 flex-1">
              {selectedRow.interactionId && (
                <div className="space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                      <Volume2 className="w-4 h-4 text-blue-600" /> Recording
                    </span>
                    {!recordingUrl && (
                      <button
                        type="button"
                        disabled={loadingRecording}
                        onClick={() => void handleLoadRecording()}
                        className="text-xs font-medium text-blue-600 hover:underline"
                      >
                        {loadingRecording ? 'Loading...' : 'Load Audio'}
                      </button>
                    )}
                  </div>
                  {recordingUrl && <audio controls src={recordingUrl} className="w-full" />}
                </div>
              )}

              <div className="space-y-2">
                <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                  <FileText className="w-4 h-4 text-blue-600" /> Transcript &amp; Extracted Variables
                </span>
                {loadingTranscript ? (
                  <div className="text-xs text-slate-500">Loading transcript...</div>
                ) : (
                  <pre className="text-[11px] bg-slate-900 text-slate-100 p-3 rounded-lg overflow-x-auto max-h-96">
                    {JSON.stringify(transcript || selectedRow.raw, null, 2)}
                  </pre>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
