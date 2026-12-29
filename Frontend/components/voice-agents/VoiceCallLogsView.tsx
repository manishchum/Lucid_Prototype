"use client";

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Building2,
  Download,
  Eye,
  FileSpreadsheet,
  FileText,
  Filter,
  PhoneOutgoing,
  RefreshCw,
  Volume2,
  X,
} from 'lucide-react';
import { exportCallLogsToExcel } from '@/lib/voice/excel-export';
import { useAuth } from '@/contexts/auth-context';
import { useTenant } from '@/contexts/tenant-context';
import { fetchWithAuth } from '@/lib/fetch-with-auth';
import {
  fetchAssignedVoiceCampaigns,
  fetchAvailableCompanies,
  type CompanyOption,
  type GlobalCatalogCampaignItem,
} from '@/lib/voice/access-api';
import {
  fetchExperienceCallLogs,
  type ExperienceCallLogItem,
} from '@/lib/voice/experience-api';
import {
  getAgentTranscript,
  listAgentInteractions,
  syncSarvamVoiceData,
} from '@/lib/voice/outbound-api';
import { type VoiceInteractionDetail } from '@/lib/voice/reports-api';
import { downloadVoiceInteractionPdf } from '@/lib/voice/voice-report-pdf';

const API_BASE = (process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');

interface NormalizedCallLogRow {
  id: string;
  campaignId: string;
  campaignName: string;
  agentId: string;
  interactionId: string | null;
  attemptedAt: string | null;
  endTime: string | null;
  durationSeconds: number | null;
  messageCount: number | string;
  userName: string;
  userContact: string;
  status: string;
  connected: boolean;
  callSummary: string;
  hasReport: boolean;
  reportDetail: VoiceInteractionDetail | null;
  raw: Record<string, unknown>;
}

function parseUtcAwareDate(ts: string): Date {
  const trimmed = ts.trim();
  // Naive ISO timestamps (without Z or ±HH:MM offset) from backend/Sarvam are UTC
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
    hour: '2-digit',
    minute: '2-digit',
  });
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

function normalizeTranscriptTurns(
  tr: Record<string, unknown> | null,
  fallbackTurns?: Array<{ speaker: string; text: string }>
): Array<{ speaker: string; text: string }> {
  const rawList =
    (tr && Array.isArray(tr.messages) && tr.messages) ||
    (tr && Array.isArray(tr.transcript) && tr.transcript) ||
    (tr && Array.isArray(tr.turns) && tr.turns) ||
    null;
  if (rawList && rawList.length > 0) {
    return rawList
      .map((item) => {
        if (!item || typeof item !== 'object') return null;
        const obj = item as Record<string, unknown>;
        const speaker = String(obj.speaker || obj.role || 'speaker');
        const text = String(obj.text || obj.content || obj.message || '').trim();
        return text ? { speaker, text } : null;
      })
      .filter((t): t is { speaker: string; text: string } => Boolean(t));
  }
  return fallbackTurns || [];
}

function buildDetailForRow(
  row: NormalizedCallLogRow,
  tr: Record<string, unknown> | null
): VoiceInteractionDetail {
  const base = row.reportDetail;
  const turns = normalizeTranscriptTurns(tr, base?.transcript_turns);
  const outputVars =
    (base?.output_variables && Object.keys(base.output_variables).length > 0 && base.output_variables) ||
    (tr?.output_agent_variables as Record<string, unknown>) ||
    (tr?.final_agent_variables as Record<string, unknown>) ||
    (row.raw?.output_agent_variables as Record<string, unknown>) ||
    (row.raw?.final_agent_variables as Record<string, unknown>) ||
    {};

  return {
    id: base?.id || row.id,
    interaction_id: row.interactionId || row.id,
    user_name: row.userName !== '—' ? row.userName : base?.user_name || null,
    masked_phone: row.userContact !== '—' ? row.userContact : base?.masked_phone || null,
    agent_name: base?.agent_name || row.agentId || 'Voice Agent',
    direction: base?.direction || 'outbound',
    created_at: row.attemptedAt || base?.created_at || null,
    duration_seconds: row.durationSeconds ?? base?.duration_seconds ?? null,
    status: row.status,
    connectivity_status: base?.connectivity_status || (row.connected ? 'connected' : null),
    campaign_name: row.campaignName || base?.campaign_name || null,
    deployment_id: base?.deployment_id || null,
    summary: base?.summary || null,
    outcome: base?.outcome || null,
    failure_reason: base?.failure_reason || null,
    gemini_report: base?.gemini_report || {},
    transcript_turns: turns,
    recording_signed_url: base?.recording_signed_url || null,
    output_variables: outputVars,
    evaluation: base?.evaluation || null,
  };
}

function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds) || seconds < 0) return '—';
  const s = Math.round(seconds);
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const rem = s % 60;
  return `${m}m ${rem}s`;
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
  const ms = parseUtcAwareDate(ts).getTime();
  return Number.isNaN(ms) ? 0 : ms;
}

function resolveCallStatus(
  rawStatus: string,
  connectivityStatus: string,
  durationSeconds: number | null
): { status: string; connected: boolean } {
  const conn = connectivityStatus.toLowerCase().trim();
  const raw = rawStatus.toLowerCase().trim();
  const nonConnectedStates = ['no_answer', 'no answer', 'busy', 'failed', 'unanswered', 'cancelled'];

  if (conn && nonConnectedStates.includes(conn)) {
    return { status: conn.replace(/_/g, ' '), connected: false };
  }
  if (raw && nonConnectedStates.includes(raw)) {
    return { status: raw.replace(/_/g, ' '), connected: false };
  }
  if (durationSeconds !== null) {
    if (durationSeconds <= 0) {
      return { status: 'no answer', connected: false };
    }
    if (durationSeconds < 60) {
      return { status: 'short call', connected: true };
    }
  }
  const finalStatus = raw || 'completed';
  return {
    status: finalStatus.replace(/_/g, ' '),
    connected: ['completed', 'connected', 'answered', 'success'].includes(finalStatus),
  };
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
  const rawStatus = String(
    pickFirst(item, ['status', 'call_status', 'interaction_status', 'completion_status', 'state']) || 'completed'
  ).toLowerCase();

  const containers = ['metrics', 'stats', 'analytics', 'summary', 'metadata', 'call_metadata', 'latency'];
  const connectivityStatus = String(
    pickNested(item, containers, ['connectivity_status']) || ''
  ).toLowerCase();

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

  const durRaw = pickNested(item, containers, [
    'duration_seconds',
    'duration_sec',
    'call_duration_seconds',
    'duration',
  ]);
  let durationSeconds: number | null =
    durRaw !== undefined && !Number.isNaN(Number(durRaw)) ? Number(durRaw) : null;
  if (durationSeconds === null && attemptedAt && endTimeRaw) {
    const startMs = toTimestampMs(attemptedAt);
    const endMs = toTimestampMs(String(endTimeRaw));
    if (startMs > 0 && endMs >= startMs) {
      durationSeconds = (endMs - startMs) / 1000;
    }
  }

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

  const userNameRaw = pickNested(item, containers, [
    'user_name',
    'name',
    'full_name',
    'candidate_name',
  ]);

  const userContactRaw = pickNested(item, containers, [
    'user_phone_number',
    'user_contact',
    'phone_number',
    'to_number',
    'recipient_phone',
  ]);

  const reportDetail =
    item.report_detail && typeof item.report_detail === 'object'
      ? (item.report_detail as VoiceInteractionDetail)
      : null;
  const hasReport = Boolean(item.has_report || reportDetail?.gemini_report || reportDetail?.summary);

  const resolved = resolveCallStatus(rawStatus, connectivityStatus, durationSeconds);
  const connected =
    typeof item.connected === 'boolean'
      ? item.connected && resolved.connected
      : typeof item.is_connected === 'boolean'
        ? item.is_connected && resolved.connected
        : resolved.connected;

  const callSummaryRaw =
    item.call_summary ||
    reportDetail?.summary ||
    pickNested(item, containers, ['call_summary', 'summary', 'interaction_summary']);
  const callSummary = callSummaryRaw ? String(callSummaryRaw).trim() : '';

  return {
    id: iid,
    campaignId,
    campaignName,
    agentId,
    interactionId: iid,
    attemptedAt,
    endTime,
    durationSeconds,
    messageCount:
      messageCountRaw !== undefined && !Number.isNaN(Number(messageCountRaw))
        ? Number(messageCountRaw)
        : '—',
    userName: userNameRaw ? String(userNameRaw) : '—',
    userContact: userContactRaw ? String(userContactRaw) : '—',
    status: resolved.status,
    connected,
    callSummary,
    hasReport,
    reportDetail,
    raw: item,
  };
}

interface AssignedCampaignOption {
  campaign_id: string;
  name: string;
  agent_id: string;
}

export const VoiceCallLogsView: React.FC = () => {
  const { isDeveloper, isSuperAdmin, isAdmin } = useAuth();
  const { activeCompanyId } = useTenant();
  const canSwitchCompanies = isDeveloper || isSuperAdmin;
  const canSyncVoice = isDeveloper || isSuperAdmin || isAdmin;

  const [companies, setCompanies] = useState<CompanyOption[]>([]);
  const [selectedCompanyId, setSelectedCompanyId] = useState<string>(activeCompanyId || 'all');
  const [campaigns, setCampaigns] = useState<AssignedCampaignOption[]>([]);
  const [selectedCampaignId, setSelectedCampaignId] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<
    'all' | 'connected' | 'short call' | 'no answer' | 'busy' | 'failed'
  >('all');

  const [rows, setRows] = useState<NormalizedCallLogRow[]>([]);
  const [loading, setLoading] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  // Detail Drawer
  const [selectedRow, setSelectedRow] = useState<NormalizedCallLogRow | null>(null);
  const [transcript, setTranscript] = useState<Record<string, unknown> | null>(null);
  const [loadingTranscript, setLoadingTranscript] = useState<boolean>(false);
  const [recordingUrl, setRecordingUrl] = useState<string | null>(null);
  const [loadingRecording, setLoadingRecording] = useState<boolean>(false);

  useEffect(() => {
    if (!canSwitchCompanies && activeCompanyId) {
      setSelectedCompanyId(activeCompanyId);
    } else if (canSwitchCompanies && activeCompanyId && selectedCompanyId === 'all') {
      setSelectedCompanyId(activeCompanyId);
    }
  }, [activeCompanyId, canSwitchCompanies, selectedCompanyId]);

  const effectiveCompanyId = canSwitchCompanies ? selectedCompanyId : activeCompanyId || selectedCompanyId;

  const loadCampaigns = useCallback(async () => {
    if (!effectiveCompanyId) return;
    try {
      const [assignedList, companiesRes] = await Promise.all([
        fetchAssignedVoiceCampaigns(effectiveCompanyId),
        canSwitchCompanies
          ? fetchAvailableCompanies().catch(() => [] as CompanyOption[])
          : Promise.resolve([] as CompanyOption[]),
      ]);
      const list: AssignedCampaignOption[] = (assignedList || [])
        .filter((c: GlobalCatalogCampaignItem) => Boolean(c.sarvam_agent_id))
        .map((c: GlobalCatalogCampaignItem) => ({
          campaign_id: c.sarvam_campaign_id || c.id,
          name: c.campaign_name,
          agent_id: c.sarvam_agent_id || '',
        }));
      setCampaigns(list);
      setCompanies(companiesRes);
      setSelectedCampaignId((prev) => {
        if (prev && list.some((c) => c.campaign_id === prev)) return prev;
        return list.length > 0 ? list[0].campaign_id : '';
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load assigned outbound campaigns');
      setCampaigns([]);
      setSelectedCampaignId('');
    }
  }, [canSwitchCompanies, effectiveCompanyId]);

  useEffect(() => {
    void loadCampaigns();
  }, [loadCampaigns]);

  const loadLogs = useCallback(async () => {
    if (!selectedCampaignId || campaigns.length === 0) {
      setRows([]);
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const companyLogs = await fetchExperienceCallLogs(effectiveCompanyId, selectedCampaignId);
      if (companyLogs.items && companyLogs.items.length > 0) {
        const mapped: NormalizedCallLogRow[] = companyLogs.items.map((lg: ExperienceCallLogItem, idx: number) => {
          const st = String(lg.status || 'completed').toLowerCase();
          let dur = lg.duration_seconds ?? null;
          if (dur === null && lg.attempted_at && lg.end_time) {
            const sMs = toTimestampMs(lg.attempted_at);
            const eMs = toTimestampMs(lg.end_time);
            if (sMs > 0 && eMs >= sMs) dur = (eMs - sMs) / 1000;
          }
          const connSt = String((lg.raw || {}).connectivity_status || '');
          const resolved = resolveCallStatus(st, connSt, dur);
          return {
            id: lg.id || `log-${idx}`,
            campaignId: lg.campaign_id || '',
            campaignName: lg.campaign_name || lg.company_name || 'Outbound Campaign',
            agentId: lg.agent_id || '',
            interactionId: lg.interaction_id,
            attemptedAt: lg.attempted_at,
            endTime: lg.end_time,
            durationSeconds: dur,
            messageCount: lg.message_count ?? '—',
            userName: lg.user_name || String((lg.raw || {}).user_name || '') || '—',
            userContact: lg.user_contact || '—',
            status: resolved.status,
            connected: resolved.connected,
            callSummary: String((lg.raw || {}).call_summary || (lg.raw || {}).summary || '').trim(),
            hasReport: Boolean(lg.has_report),
            reportDetail: null,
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

      const campaign = campaigns.find((c) => c.campaign_id === selectedCampaignId);
      const agentId = campaign?.agent_id;
      if (!campaign || !agentId) {
        setRows([]);
        return;
      }
      const res = await listAgentInteractions(agentId);
      const items = ((res.items || res.interactions || []) as Array<Record<string, unknown>>).filter((item) => {
        const itemCamp = item.campaign_id ? String(item.campaign_id).trim() : '';
        return !itemCamp || itemCamp === campaign.campaign_id;
      });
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
  }, [campaigns, effectiveCompanyId, selectedCampaignId]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  useEffect(() => {
    return () => {
      if (recordingUrl) URL.revokeObjectURL(recordingUrl);
    };
  }, [recordingUrl]);

  const filteredRows = useMemo(() => {
    if (statusFilter === 'all') return rows;
    if (statusFilter === 'connected') return rows.filter((r) => r.connected);
    return rows.filter((r) => r.status === statusFilter);
  }, [rows, statusFilter]);

  const handleBulkDownloadExcel = async () => {
    if (filteredRows.length === 0) return;

    const excelRows = filteredRows.map((row) => ({
      attemptedAt: formatDateTime(row.attemptedAt),
      userName: row.userName,
      phoneNumber: row.userContact,
      status: row.status.toUpperCase(),
      callSummary: row.callSummary,
    }));

    const campaignName =
      campaigns.find((c) => c.campaign_id === selectedCampaignId)?.name || 'voice_call_logs';
    await exportCallLogsToExcel(excelRows, campaignName);
  };

  const openDetail = async (row: NormalizedCallLogRow) => {
    setSelectedRow(row);
    setTranscript(null);
    if (recordingUrl) {
      URL.revokeObjectURL(recordingUrl);
      setRecordingUrl(null);
    }
    if (!row.interactionId) return;

    setLoadingTranscript(true);
    setLoadingRecording(true);

    const loadTranscriptPromise = getAgentTranscript(row.agentId, row.interactionId)
      .then((tr) => {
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
      })
      .catch(() => {
        setTranscript(null);
      })
      .finally(() => {
        setLoadingTranscript(false);
      });

    const loadRecordingPromise = fetchWithAuth(
      `${API_BASE}/api/voice/operations/agents/${encodeURIComponent(
        row.agentId
      )}/recordings/${encodeURIComponent(row.interactionId)}`
    )
      .then(async (res) => {
        if (!res.ok) return;
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        setRecordingUrl(url);
      })
      .catch(() => {
        // Recording unavailable
      })
      .finally(() => {
        setLoadingRecording(false);
      });

    await Promise.all([loadTranscriptPromise, loadRecordingPromise]);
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
          {canSwitchCompanies && (
            <div className="flex items-center gap-2 bg-white border border-blue-200/80 rounded-lg px-3 py-1.5 shadow-sm">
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
          )}

          <div className="flex items-center gap-2 bg-white border border-violet-200/80 rounded-lg px-3 py-1.5 shadow-sm">
            <PhoneOutgoing className="w-4 h-4 text-violet-600" />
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

          <div className="flex items-center gap-2 bg-white border border-slate-200 rounded-lg px-3 py-1.5 shadow-sm">
            <Filter className="w-3.5 h-3.5 text-purple-600" />
            <select
              value={statusFilter}
              onChange={(e) =>
                setStatusFilter(
                  e.target.value as 'all' | 'connected' | 'short call' | 'no answer' | 'busy' | 'failed'
                )
              }
              aria-label="Filter call logs by status"
              className="text-xs font-medium text-slate-800 bg-transparent focus:outline-none"
            >
              <option value="all">All Statuses</option>
              <option value="connected">Connected</option>
              <option value="short call">Short Call</option>
              <option value="no answer">No Answer</option>
              <option value="busy">Busy</option>
              <option value="failed">Failed</option>
            </select>
          </div>

          <button
            type="button"
            onClick={() => void handleBulkDownloadExcel()}
            disabled={loading || filteredRows.length === 0}
            className="inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium rounded-lg border border-emerald-200 bg-emerald-50/70 hover:bg-emerald-100 text-emerald-700 disabled:opacity-50 transition-colors"
          >
            <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-600" /> Download Excel
          </button>

          <button
            type="button"
            onClick={() => {
              void (async () => {
                if (canSyncVoice) {
                  await syncSarvamVoiceData().catch(() => {});
                  await loadCampaigns();
                }
                await loadLogs();
              })();
            }}
            disabled={loading}
            className="inline-flex items-center gap-1.5 px-3.5 py-1.5 text-xs font-medium rounded-lg bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-700 hover:to-purple-700 text-white shadow-sm transition-all disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-xs text-red-800">{error}</div>
      )}

      {/* Call Logs Table */}
      <div className="bg-white rounded-xl border border-violet-200/80 shadow-sm overflow-hidden">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-xs">
            <thead className="bg-violet-50/60 text-slate-600 font-semibold border-b border-violet-100">
              <tr>
                <th className="px-4 py-3 text-left">Attempted At</th>
                <th className="px-4 py-3 text-left">User Name</th>
                <th className="px-4 py-3 text-left">Phone Number</th>
                <th className="px-4 py-3 text-left">Duration</th>
                <th className="px-4 py-3 text-left">Status</th>
                <th className="px-4 py-3 text-right">Reports</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {loading ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                    Loading call logs...
                  </td>
                </tr>
              ) : filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-8 text-center text-slate-500">
                    No calls found for this campaign.
                  </td>
                </tr>
              ) : (
                filteredRows.map((row) => (
                  <tr
                    key={row.id}
                    onClick={() => void openDetail(row)}
                    className="hover:bg-violet-50/30 cursor-pointer transition-colors"
                  >
                    <td className="px-4 py-3 text-slate-700 whitespace-nowrap">{formatDateTime(row.attemptedAt)}</td>
                    <td className="px-4 py-3 text-slate-900 font-semibold whitespace-nowrap">{row.userName}</td>
                    <td className="px-4 py-3 text-slate-700 font-mono whitespace-nowrap">{row.userContact}</td>
                    <td className="px-4 py-3 text-slate-700 whitespace-nowrap">{formatDuration(row.durationSeconds)}</td>
                    <td className="px-4 py-3">
                      <span
                        className={`inline-flex px-2.5 py-0.5 rounded-full text-[10px] font-semibold uppercase border ${
                          row.status === 'short call'
                            ? 'bg-amber-50 text-amber-700 border-amber-200'
                            : !row.connected
                              ? 'bg-rose-50 text-rose-700 border-rose-200'
                              : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                        }`}
                      >
                        {row.status}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                      <div className="inline-flex items-center justify-end gap-2">
                        <button
                          type="button"
                          onClick={() => void openDetail(row)}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-700 hover:to-purple-700 text-white text-[11px] font-medium shadow-sm transition-all"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          View Report
                        </button>
                        {row.hasReport && row.reportDetail && (
                          <button
                            type="button"
                            onClick={() => downloadVoiceInteractionPdf(row.reportDetail!, row.userContact)}
                            className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-violet-50 hover:bg-violet-100 text-violet-700 border border-violet-200 text-[11px] font-medium transition-colors"
                          >
                            <Download className="w-3.5 h-3.5" />
                            PDF
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Interaction Report Detail Modal (same format as Individual Reports) */}
      {selectedRow && (() => {
        const modalDetail = buildDetailForRow(selectedRow, transcript);
        const gr = (modalDetail.gemini_report || {}) as Record<string, unknown>;
        const execSummary = gr.executive_summary || modalDetail.summary;
        const userIntent = gr.user_intent;
        const keyFindings = Array.isArray(gr.key_findings) ? (gr.key_findings as unknown[]) : [];
        const followUps = Array.isArray(gr.follow_up_recommendations)
          ? (gr.follow_up_recommendations as unknown[])
          : [];
        const outputVars = modalDetail.output_variables || {};

        return (
          <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
            <div className="bg-white rounded-2xl border border-slate-200 shadow-xl max-w-5xl w-[92vw] max-h-[92vh] overflow-y-auto p-6 space-y-5">
              <div className="flex items-center justify-between border-b border-slate-100 pb-4">
                <div>
                  <h2 className="text-lg font-bold text-slate-900">Interaction Report Detail</h2>
                </div>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => downloadVoiceInteractionPdf(modalDetail, selectedRow.userContact)}
                    className="inline-flex items-center gap-1.5 h-8 px-3 text-xs font-medium rounded-lg bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-700 hover:to-purple-700 text-white shadow-sm transition-all"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Download PDF
                  </button>
                  <button
                    type="button"
                    onClick={() => setSelectedRow(null)}
                    className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
                  >
                    <X className="w-4 h-4" />
                  </button>
                </div>
              </div>

              <div className="space-y-5 text-xs">
                {/* 1. Call Information */}
                <section className="rounded-xl bg-blue-50/40 border border-blue-200/80 p-4 space-y-2.5">
                  <div className="font-semibold text-blue-950 text-sm">1. Call Information</div>
                  <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-slate-700">
                    <div><span className="text-slate-500">User Name: </span><span className="font-medium text-slate-900">{selectedRow.userName}</span></div>
                    <div><span className="text-slate-500">Phone: </span><span className="font-mono text-slate-900">{selectedRow.userContact}</span></div>
                    <div><span className="text-slate-500">Direction: </span><span className="capitalize font-medium text-blue-700">{modalDetail.direction}</span></div>
                    <div><span className="text-slate-500">Date/Time: </span>{formatDateTime(modalDetail.created_at)}</div>
                    <div><span className="text-slate-500">Duration: </span><span className="font-medium text-slate-900">{formatDuration(modalDetail.duration_seconds)}</span></div>
                    <div>
                      <span className="text-slate-500">Status: </span>
                      <span className="inline-flex px-2 py-0.5 rounded-full text-[10px] font-semibold capitalize bg-emerald-50 text-emerald-700 border border-emerald-200">
                        {modalDetail.status}
                      </span>
                    </div>
                    <div className="col-span-2"><span className="text-slate-500">Campaign/Deployment: </span><span className="font-medium text-slate-900">{modalDetail.campaign_name || modalDetail.deployment_id || '—'}</span></div>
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
                      {String(gr.call_outcome || modalDetail.outcome || '—')}
                    </span>
                  </div>
                  {modalDetail.failure_reason && (
                    <div className="text-rose-700 bg-rose-50 border border-rose-200 rounded-lg px-3 py-1.5"><span className="font-medium">Failure Reason: </span>{modalDetail.failure_reason}</div>
                  )}
                  <p className="text-slate-700 leading-relaxed whitespace-pre-wrap">
                    {execSummary ? String(execSummary) : 'No AI-generated summary recorded for this interaction.'}
                  </p>
                  {Boolean(userIntent) && (
                    <div className="pt-1">
                      <span className="text-slate-500">User Intent: </span>
                      <span className="text-slate-800 font-medium">{String(userIntent)}</span>
                    </div>
                  )}
                  {keyFindings.length > 0 && (
                    <div className="pt-1">
                      <div className="text-slate-500 font-medium mb-1">Key Findings:</div>
                      <ul className="list-disc pl-4 text-slate-700 space-y-0.5">
                        {keyFindings.map((f, i) => (
                          <li key={i}>{String(f)}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                  {followUps.length > 0 && (
                    <div className="pt-1">
                      <div className="text-slate-500 font-medium mb-1">Follow-up Recommendations:</div>
                      <ul className="list-disc pl-4 text-slate-700 space-y-0.5">
                        {followUps.map((rec, i) => (
                          <li key={i}>{String(rec)}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </section>

                {/* 3. Output Variables */}
                <section className="rounded-xl border border-violet-200/80 p-4 space-y-2.5">
                  <div className="font-semibold text-slate-900 text-sm">3. Output Variables</div>
                  {Object.keys(outputVars).length === 0 ? (
                    <p className="text-slate-500">No extracted output variables.</p>
                  ) : (
                    <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
                      {Object.entries(outputVars).map(([k, v]) => (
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

                {/* 4. Audio Recording */}
                <section className="rounded-xl border border-indigo-200/80 bg-indigo-50/25 p-4 space-y-2">
                  <div className="font-semibold text-slate-900 text-sm flex items-center gap-2">
                    <span className="w-6 h-6 rounded-md bg-indigo-100 text-indigo-700 flex items-center justify-center">
                      <Volume2 className="w-3.5 h-3.5" />
                    </span>
                    4. Audio Recording
                  </div>
                  {loadingRecording ? (
                    <p className="text-slate-500">Loading audio recording...</p>
                  ) : recordingUrl ? (
                    <audio controls src={recordingUrl} className="w-full" />
                  ) : (
                    <p className="text-slate-500">Recording unavailable or expired.</p>
                  )}
                </section>

                {/* 5. Conversation / Transcript */}
                <section className="rounded-xl border border-purple-200/80 p-4 space-y-2.5">
                  <div className="font-semibold text-slate-900 text-sm">5. Conversation / Transcript</div>
                  {loadingTranscript ? (
                    <p className="text-slate-500">Loading transcript...</p>
                  ) : modalDetail.transcript_turns.length === 0 ? (
                    <p className="text-slate-500">Transcript not available.</p>
                  ) : (
                    <div className="max-h-60 overflow-y-auto space-y-2 bg-slate-50/80 border border-slate-200/70 rounded-lg p-3">
                      {modalDetail.transcript_turns.map((t, idx) => {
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

                {/* 6. Evaluation / Performance */}
                {modalDetail.evaluation && (
                  <section className="rounded-xl border border-amber-200/80 bg-amber-50/30 p-4 space-y-2">
                    <div className="font-semibold text-slate-900 text-sm">6. Evaluation / Performance</div>
                    {modalDetail.evaluation.score !== null && (
                      <div>
                        <span className="text-slate-500">Score: </span>
                        <span className="inline-flex px-2 py-0.5 rounded-full text-xs font-bold bg-amber-100 text-amber-800 border border-amber-200">
                          {modalDetail.evaluation.score}
                        </span>
                      </div>
                    )}
                    {modalDetail.evaluation.feedback && <p className="text-slate-700">{modalDetail.evaluation.feedback}</p>}
                  </section>
                )}
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
};
