"use client";

import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertCircle,
  Eye,
  Link2Off,
  PauseCircle,
  PhoneOutgoing,
  RefreshCw,
  Search,
  FolderSync,
} from 'lucide-react';
import {
  fetchOutboundCampaignDetail,
  fetchOutboundCampaigns,
  syncSarvamVoiceData,
} from '@/lib/voice/outbound-api';
import type {
  OutboundCampaignDetail,
  OutboundCampaignListSummary,
  OutboundCampaignSummary,
} from '@/types/outbound-campaigns';
import { OutboundCampaignDetailView } from './OutboundCampaignDetailView';

const STATUS_STYLES: Record<string, string> = {
  active: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  paused: 'bg-amber-50 text-amber-700 border-amber-200',
  scheduled: 'bg-blue-50 text-blue-700 border-blue-200',
  ended: 'bg-slate-100 text-slate-700 border-slate-200',
  cancelled: 'bg-red-50 text-red-700 border-red-200',
};

function formatDate(ts: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString();
}

function formatSchedule(campaign: OutboundCampaignSummary): string {
  const s = campaign.allowed_schedule;
  if (!s) return '—';
  const windowStr =
    s.allowed_start_time && s.allowed_end_time
      ? `${s.allowed_start_time}–${s.allowed_end_time}`
      : '';
  const tzStr = s.timezone || '';
  return [windowStr, tzStr].filter(Boolean).join(' · ') || '—';
}

export const OutboundCampaignsDashboard: React.FC = () => {
  const [campaigns, setCampaigns] = useState<OutboundCampaignSummary[]>([]);
  const [summary, setSummary] = useState<OutboundCampaignListSummary>({
    total_campaigns: 0,
    active_campaigns: 0,
    paused_campaigns: 0,
    total_agents: 0,
  });

  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');

  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  const [syncing, setSyncing] = useState<boolean>(false);
  const [syncNotice, setSyncNotice] = useState<string | null>(null);

  const [selectedCampaignId, setSelectedCampaignId] = useState<string | null>(null);
  const [detailData, setDetailData] = useState<OutboundCampaignDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState<boolean>(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchOutboundCampaigns({
        status: statusFilter,
        search: searchQuery,
      });
      setCampaigns(res.items);
      setSummary(res.summary);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Failed to load outbound campaigns.'
      );
    } finally {
      setLoading(false);
    }
  }, [statusFilter, searchQuery]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleSyncAgents = async () => {
    setSyncing(true);
    setSyncNotice(null);
    setError(null);
    try {
      const res = await syncSarvamVoiceData();
      setSyncNotice(
        `Synced ${res.campaigns.fetched} campaign(s) (${res.campaigns.inserted} inserted, ${res.campaigns.updated} updated) and ${res.agents.fetched} agent(s) (${res.agents.inserted} inserted, ${res.agents.updated} updated).`
      );
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to sync campaigns and agents from Sarvam.');
    } finally {
      setSyncing(false);
    }
  };

  const openDetail = useCallback(async (campaignId: string) => {
    setSelectedCampaignId(campaignId);
    setDetailLoading(true);
    setDetailError(null);
    setDetailData(null);
    try {
      const detail = await fetchOutboundCampaignDetail(campaignId);
      setDetailData(detail);
    } catch (err) {
      setDetailError(err instanceof Error ? err.message : 'Failed to load campaign details.');
    } finally {
      setDetailLoading(false);
    }
  }, []);

  if (selectedCampaignId) {
    return (
      <OutboundCampaignDetailView
        campaign={detailData}
        loading={detailLoading}
        error={detailError}
        onBack={() => {
          setSelectedCampaignId(null);
          setDetailData(null);
          setDetailError(null);
        }}
        onRetry={() => openDetail(selectedCampaignId)}
      />
    );
  }

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Outbound Campaigns</h1>
          <p className="text-sm text-slate-500 mt-1">
            Manage and monitor outbound voice campaigns connected through Sarvam.
          </p>
        </div>
        <div className="flex items-center gap-2.5">
          <button
            onClick={handleSyncAgents}
            disabled={syncing}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg border border-slate-200 bg-white text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <FolderSync className={`w-4 h-4 ${syncing ? 'animate-spin' : ''}`} />
            {syncing ? 'Syncing from Sarvam...' : 'Sync from Sarvam'}
          </button>
          <button
            onClick={loadData}
            disabled={loading}
            className="inline-flex items-center gap-2 px-3.5 py-2 rounded-lg bg-blue-600 text-white text-sm font-medium hover:bg-blue-700 disabled:opacity-50"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Sync Notice */}
      {syncNotice && (
        <div className="bg-emerald-50 border border-emerald-200 rounded-xl px-4 py-3 text-sm text-emerald-800 flex items-center justify-between">
          <span>{syncNotice}</span>
          <button
            onClick={() => setSyncNotice(null)}
            className="text-xs font-medium text-emerald-700 hover:underline"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Error Banner */}
      {error && (
        <div className="bg-red-50 border border-red-200 rounded-xl p-4 flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-red-600 mt-0.5 shrink-0" />
          <div className="flex-1">
            <h3 className="text-sm font-semibold text-red-900">Unable to load outbound campaigns</h3>
            <p className="text-sm text-red-700 mt-0.5">{error}</p>
          </div>
          <button
            onClick={loadData}
            className="px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-medium hover:bg-red-700"
          >
            Retry
          </button>
        </div>
      )}

      {/* Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Total Outbound Campaigns</span>
            <PhoneOutgoing className="w-4 h-4 text-blue-600" />
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.total_campaigns}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Active Campaigns</span>
            <Activity className="w-4 h-4 text-emerald-600" />
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.active_campaigns}</p>
        </div>
        <div className="bg-white rounded-xl border border-slate-200 p-4">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>Paused Campaigns</span>
            <PauseCircle className="w-4 h-4 text-amber-600" />
          </div>
          <p className="text-2xl font-semibold text-slate-900 mt-2">{summary.paused_campaigns}</p>
        </div>
      </div>

      {/* Filters */}
      <div className="bg-white rounded-xl border border-slate-200 p-4 flex flex-col md:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            placeholder="Search by campaign name or external ID..."
            className="w-full pl-9 pr-3 py-2 text-sm border border-slate-200 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          aria-label="Filter by campaign status"
          className="px-3 py-2 text-sm border border-slate-200 rounded-lg bg-white text-slate-700"
        >
          <option value="all">All Statuses</option>
          <option value="active">Active</option>
          <option value="paused">Paused</option>
          <option value="scheduled">Scheduled</option>
          <option value="ended">Ended</option>
          <option value="cancelled">Cancelled</option>
        </select>
      </div>

      {/* Campaigns Table */}
      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden">
        {loading ? (
          <div className="p-12 flex flex-col items-center justify-center gap-3">
            <div className="w-7 h-7 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
            <p className="text-sm text-slate-500">Fetching live outbound campaigns from Sarvam...</p>
          </div>
        ) : campaigns.length === 0 ? (
          <div className="p-12 text-center space-y-2">
            <PhoneOutgoing className="w-8 h-8 text-slate-300 mx-auto" />
            <h3 className="text-sm font-medium text-slate-900">No outbound campaigns found</h3>
            <p className="text-xs text-slate-500">
              {error
                ? 'Resolve the connection error above and retry.'
                : 'Try clearing your filters or verify campaigns in your Sarvam workspace.'}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/80 text-xs font-semibold text-slate-600">
                  <th className="py-3 px-4">Campaign Name</th>
                  <th className="py-3 px-4">Campaign ID</th>
                  <th className="py-3 px-4">Agent</th>
                  <th className="py-3 px-4">Agent ID</th>
                  <th className="py-3 px-4">Status</th>
                  <th className="py-3 px-4">Schedule</th>
                  <th className="py-3 px-4">Last Updated</th>
                  <th className="py-3 px-4 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {campaigns.map((camp) => {
                  const statusClass =
                    STATUS_STYLES[camp.status] || 'bg-slate-100 text-slate-700 border-slate-200';
                  return (
                    <tr key={camp.campaign_id} className="hover:bg-slate-50/60">
                      <td className="py-3 px-4 font-medium text-slate-900">{camp.name}</td>
                      <td className="py-3 px-4 font-mono text-xs text-slate-600">
                        {camp.campaign_id}
                      </td>
                      <td className="py-3 px-4">
                        {camp.linked_agent ? (
                          <span className="text-slate-900 font-medium">
                            {camp.linked_agent.external_agent_name}
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 text-xs text-amber-700 bg-amber-50 border border-amber-200 px-2 py-0.5 rounded-full">
                            <Link2Off className="w-3 h-3" />
                            Unlinked
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-4 font-mono text-xs text-slate-600">
                        {camp.app_id || '—'}
                      </td>
                      <td className="py-3 px-4">
                        <span
                          className={`inline-block px-2.5 py-0.5 rounded-full text-xs font-medium capitalize border ${statusClass}`}
                        >
                          {camp.status}
                        </span>
                      </td>
                      <td className="py-3 px-4 text-xs text-slate-600">
                        {formatSchedule(camp)}
                      </td>
                      <td className="py-3 px-4 text-xs text-slate-600">
                        {formatDate(camp.updated_at)}
                      </td>
                      <td className="py-3 px-4 text-right">
                        <button
                          onClick={() => openDetail(camp.campaign_id)}
                          className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-100"
                        >
                          <Eye className="w-3.5 h-3.5" />
                          View Details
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
  );
};
