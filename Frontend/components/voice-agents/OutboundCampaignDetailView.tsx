"use client";

import React from 'react';
import {
  ArrowLeft,
  Bot,
  Calendar,
  Clock,
  Link2,
  Link2Off,
  Phone,
  RefreshCw,
  Settings,
  AlertCircle,
  Users,
  Code2,
} from 'lucide-react';
import type { OutboundCampaignDetail } from '@/types/outbound-campaigns';

interface OutboundCampaignDetailViewProps {
  campaign: OutboundCampaignDetail | null;
  loading: boolean;
  error: string | null;
  onBack: () => void;
  onRetry: () => void;
}

function formatTimestamp(ts: string | null): string {
  if (!ts) return '—';
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return ts;
  return d.toLocaleString();
}

export const OutboundCampaignDetailView: React.FC<OutboundCampaignDetailViewProps> = ({
  campaign,
  loading,
  error,
  onBack,
  onRetry,
}) => {
  if (loading) {
    return (
      <div className="p-6 max-w-6xl mx-auto">
        <button
          onClick={onBack}
          className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-900 mb-6"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Outbound Campaigns
        </button>
        <div className="bg-white rounded-xl border border-slate-200 p-12 flex flex-col items-center justify-center gap-3">
          <div className="w-8 h-8 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
          <p className="text-sm text-slate-500">Loading campaign details from Sarvam...</p>
        </div>
      </div>
    );
  }

  if (error || !campaign) {
    return (
      <div className="p-6 max-w-6xl mx-auto">
        <button
          onClick={onBack}
          className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-900 mb-6"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Outbound Campaigns
        </button>
        <div className="bg-red-50 border border-red-200 rounded-xl p-6 flex items-start gap-3">
          <AlertCircle className="w-5 h-5 text-red-600 mt-0.5 shrink-0" />
          <div className="flex-1">
            <h3 className="text-sm font-semibold text-red-900">Failed to load campaign details</h3>
            <p className="text-sm text-red-700 mt-1">{error || 'Campaign not found.'}</p>
            <button
              onClick={onRetry}
              className="mt-3 inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-red-600 text-white text-xs font-medium hover:bg-red-700"
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Retry
            </button>
          </div>
        </div>
      </div>
    );
  }

  const schedule = campaign.allowed_schedule;

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div className="flex items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={onBack}
            className="p-2 rounded-lg border border-slate-200 bg-white text-slate-600 hover:text-slate-900 hover:bg-slate-50"
            aria-label="Back to Outbound Campaigns"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="text-xl font-semibold text-slate-900">{campaign.name}</h1>
              <span className="px-2.5 py-0.5 rounded-full text-xs font-medium capitalize bg-slate-100 text-slate-700 border border-slate-200">
                {campaign.status}
              </span>
            </div>
            {campaign.description && (
              <p className="text-sm text-slate-500 mt-0.5">{campaign.description}</p>
            )}
          </div>
        </div>
        <button
          onClick={onRetry}
          className="inline-flex items-center gap-2 px-3 py-2 rounded-lg border border-slate-200 bg-white text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="w-4 h-4" />
          Refresh
        </button>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        {/* Campaign Overview & External IDs */}
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Settings className="w-4 h-4 text-slate-500" />
            Campaign Overview &amp; External IDs
          </div>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-slate-500">External Campaign ID</dt>
              <dd className="font-mono text-xs text-slate-800 mt-0.5 break-all">{campaign.campaign_id}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Provider</dt>
              <dd className="text-slate-800 capitalize mt-0.5">{campaign.provider}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Start Timestamp</dt>
              <dd className="text-slate-800 mt-0.5">{formatTimestamp(campaign.start_timestamp)}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">End Timestamp</dt>
              <dd className="text-slate-800 mt-0.5">{formatTimestamp(campaign.end_timestamp)}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Created At</dt>
              <dd className="text-slate-800 mt-0.5">{formatTimestamp(campaign.created_at)}</dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">Last Updated</dt>
              <dd className="text-slate-800 mt-0.5">{formatTimestamp(campaign.updated_at)}</dd>
            </div>
          </dl>
        </section>

        {/* Linked Agent Information */}
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Bot className="w-4 h-4 text-slate-500" />
              Linked Voice Agent
            </div>
            {campaign.is_agent_linked ? (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                <Link2 className="w-3 h-3" />
                Linked in Lucid
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-amber-50 text-amber-700 border border-amber-200">
                <Link2Off className="w-3 h-3" />
                Unlinked
              </span>
            )}
          </div>
          <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
            <div>
              <dt className="text-xs text-slate-500">Sarvam App ID</dt>
              <dd className="font-mono text-xs text-slate-800 mt-0.5 break-all">
                {campaign.app_id || '—'}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500">App Version</dt>
              <dd className="text-slate-800 mt-0.5">
                {campaign.app_version !== null ? `v${campaign.app_version}` : '—'}
              </dd>
            </div>
            {campaign.linked_agent ? (
              <>
                <div>
                  <dt className="text-xs text-slate-500">Lucid Agent Name</dt>
                  <dd className="text-slate-900 font-medium mt-0.5">
                    {campaign.linked_agent.external_agent_name}
                  </dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-500">Lucid Record ID</dt>
                  <dd className="font-mono text-xs text-slate-800 mt-0.5 break-all">
                    {campaign.linked_agent.id}
                  </dd>
                </div>
              </>
            ) : (
              <div className="sm:col-span-2 text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-lg p-3">
                No matching record found in <code className="font-mono">outbound_agents</code> for this
                Sarvam <code className="font-mono">app_id</code>. Use <strong>Sync Agents</strong> on
                the dashboard to import and link it.
              </div>
            )}
          </dl>
        </section>

        {/* Schedule Configuration */}
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Calendar className="w-4 h-4 text-slate-500" />
            Schedule Configuration
          </div>
          {schedule ? (
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-xs text-slate-500">Timezone</dt>
                <dd className="text-slate-800 mt-0.5">{schedule.timezone || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Dialing Window</dt>
                <dd className="text-slate-800 mt-0.5">
                  {schedule.allowed_start_time && schedule.allowed_end_time
                    ? `${schedule.allowed_start_time} – ${schedule.allowed_end_time}`
                    : '—'}
                </dd>
              </div>
              <div className="sm:col-span-2">
                <dt className="text-xs text-slate-500">Allowed Days</dt>
                <dd className="flex flex-wrap gap-1.5 mt-1">
                  {schedule.allowed_days.length > 0 ? (
                    schedule.allowed_days.map((day) => (
                      <span
                        key={day}
                        className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-xs font-medium"
                      >
                        {day}
                      </span>
                    ))
                  ) : (
                    <span className="text-slate-500">—</span>
                  )}
                </dd>
              </div>
            </dl>
          ) : (
            <p className="text-sm text-slate-500">No schedule configuration returned by Sarvam.</p>
          )}
        </section>

        {/* Connection & Sarvam Config */}
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Phone className="w-4 h-4 text-slate-500" />
            Connection &amp; Dialing Configuration
          </div>
          <dl className="space-y-3 text-sm">
            <div>
              <dt className="text-xs text-slate-500">Attempts Per Second</dt>
              <dd className="text-slate-800 mt-0.5">
                {campaign.attempts_per_second !== null ? campaign.attempts_per_second : '—'}
              </dd>
            </div>
            <div>
              <dt className="text-xs text-slate-500 mb-1">Connections</dt>
              {campaign.connection_configs.length > 0 ? (
                <div className="space-y-2">
                  {campaign.connection_configs.map((conn, idx) => (
                    <div
                      key={`${conn.connection_id || idx}`}
                      className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs space-y-1"
                    >
                      <div className="flex justify-between">
                        <span className="text-slate-500">Connection ID:</span>
                        <span className="font-mono text-slate-800">{conn.connection_id || '—'}</span>
                      </div>
                      <div className="flex justify-between">
                        <span className="text-slate-500">Numbers ({conn.phone_numbers_count}):</span>
                        <span className="font-mono text-slate-800">
                          {conn.masked_phone_numbers.join(', ') || '—'}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="text-slate-500">No connection configs returned.</p>
              )}
            </div>
            {Object.keys(campaign.retry_config || {}).length > 0 && (
              <div>
                <dt className="text-xs text-slate-500 flex items-center gap-1 mb-1">
                  <Clock className="w-3.5 h-3.5" />
                  Retry Configuration
                </dt>
                <pre className="text-xs bg-slate-50 border border-slate-200 rounded-lg p-2.5 overflow-x-auto text-slate-700">
                  {JSON.stringify(campaign.retry_config, null, 2)}
                </pre>
              </div>
            )}
          </dl>
        </section>
      </div>

      {/* Cohort & Audience Summary */}
      {(campaign.cohorts?.length || Object.keys(campaign.stats || {}).length > 0) && (
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Users className="w-4 h-4 text-slate-500" />
              Cohort &amp; Audience Summary
            </div>
            {typeof campaign.stats?.total_users === 'number' && (
              <span className="text-xs font-medium text-slate-600 bg-slate-100 px-2.5 py-1 rounded-full">
                Total Users: {campaign.stats.total_users}
              </span>
            )}
          </div>
          {campaign.cohorts && campaign.cohorts.length > 0 ? (
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs border-collapse">
                <thead>
                  <tr className="border-b border-slate-200 text-slate-500">
                    <th className="py-2 pr-4">Cohort Name</th>
                    <th className="py-2 pr-4">Cohort ID</th>
                    <th className="py-2 pr-4">Status</th>
                    <th className="py-2 pr-4">Records</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {campaign.cohorts.map((coh, idx) => {
                    const result = (coh.result as Record<string, unknown> | undefined) || {};
                    return (
                      <tr key={String(coh.cohort_id || idx)}>
                        <td className="py-2 pr-4 font-medium text-slate-800">{String(coh.name || '—')}</td>
                        <td className="py-2 pr-4 font-mono text-slate-600">{String(coh.cohort_id || '—')}</td>
                        <td className="py-2 pr-4 capitalize text-slate-700">{String(coh.status || '—')}</td>
                        <td className="py-2 pr-4 text-slate-600">
                          {typeof result.total_records === 'number'
                            ? `${result.valid_records ?? 0}/${result.total_records} valid`
                            : '—'}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-xs text-slate-500">No cohort records synced for this campaign.</p>
          )}
        </section>
      )}

      {/* Expandable Technical Details */}
      {(campaign.raw_sarvam_response || Object.keys(campaign.provider_metadata || {}).length > 0) && (
        <details className="bg-white rounded-xl border border-slate-200 p-5">
          <summary className="cursor-pointer flex items-center gap-2 text-sm font-semibold text-slate-800 select-none">
            <Code2 className="w-4 h-4 text-slate-500" />
            Technical Details (Persisted Provider Metadata &amp; Raw Sarvam Response)
          </summary>
          <div className="mt-4 space-y-4">
            {Object.keys(campaign.provider_metadata || {}).length > 0 && (
              <div>
                <h4 className="text-xs font-medium text-slate-500 mb-1">Provider Metadata</h4>
                <pre className="text-xs bg-slate-50 border border-slate-200 rounded-lg p-3 overflow-x-auto text-slate-700">
                  {JSON.stringify(campaign.provider_metadata, null, 2)}
                </pre>
              </div>
            )}
            {campaign.raw_sarvam_response && (
              <div>
                <h4 className="text-xs font-medium text-slate-500 mb-1">Raw Sarvam Response</h4>
                <pre className="text-xs bg-slate-50 border border-slate-200 rounded-lg p-3 overflow-x-auto text-slate-700 max-h-96">
                  {JSON.stringify(campaign.raw_sarvam_response, null, 2)}
                </pre>
              </div>
            )}
          </div>
        </details>
      )}
    </div>
  );
};
