"use client";

import React, { useCallback, useEffect, useState } from 'react';
import {
  ArrowLeft,
  Calendar,
  Clock,
  Edit3,
  Loader2,
  MessageSquare,
  RefreshCw,
  AlertCircle,
  Save,
  Trash2,
  X,
} from 'lucide-react';
import { useAuth } from '@/contexts/auth-context';
import {
  deleteCampaignScenario,
  fetchCampaignScenario,
  saveCampaignScenario,
  type VoiceScenarioRecord,
  type VoiceScenarioUpsertInput,
} from '@/lib/voice/experience-api';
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

function formatRetryLabel(key: string): string {
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function renderRetryRows(retryConfig: Record<string, unknown>) {
  const retryOn = retryConfig.retry_on;
  const rows: Array<{ label: string; value: string }> = [];
  const hiddenKeys = new Set([
    'retry_on',
    'retry_interval_minutes',
    'prioritize_fewer_retries',
    'provider_error',
  ]);

  if (retryOn && typeof retryOn === 'object' && !Array.isArray(retryOn)) {
    for (const [condition, cfg] of Object.entries(retryOn as Record<string, unknown>)) {
      if (condition.toLowerCase().includes('provider')) continue;
      if (cfg && typeof cfg === 'object' && !Array.isArray(cfg)) {
        const obj = cfg as Record<string, unknown>;
        const enabled = obj.enabled === true;
        const details: string[] = [enabled ? 'Enabled' : 'Disabled'];
        if (enabled && obj.max_retries != null) details.push(`Max retries: ${obj.max_retries}`);
        rows.push({ label: formatRetryLabel(condition), value: details.join(' · ') });
      } else {
        rows.push({ label: formatRetryLabel(condition), value: String(cfg ?? '—') });
      }
    }
  }

  for (const [k, v] of Object.entries(retryConfig)) {
    if (hiddenKeys.has(k.toLowerCase()) || k.toLowerCase().includes('provider')) continue;
    if (v === null || v === undefined) continue;
    if (typeof v !== 'object') {
      rows.push({ label: formatRetryLabel(k), value: String(v) });
    }
  }

  return rows;
}

export const OutboundCampaignDetailView: React.FC<OutboundCampaignDetailViewProps> = ({
  campaign,
  loading,
  error,
  onBack,
  onRetry,
}) => {
  const { isDeveloper } = useAuth();
  const [scenario, setScenario] = useState<VoiceScenarioRecord | null>(null);
  const [scenarioLoading, setScenarioLoading] = useState<boolean>(false);
  const [editingScenario, setEditingScenario] = useState<boolean>(false);
  const [savingScenario, setSavingScenario] = useState<boolean>(false);
  const [deletingScenario, setDeletingScenario] = useState<boolean>(false);
  const [scenarioError, setScenarioError] = useState<string | null>(null);
  const [draftScenario, setDraftScenario] = useState<VoiceScenarioUpsertInput | null>(null);

  const loadScenario = useCallback(async (cid: string) => {
    setScenarioLoading(true);
    setScenarioError(null);
    try {
      const res = await fetchCampaignScenario(cid);
      setScenario(res);
    } catch {
      setScenario(null);
    } finally {
      setScenarioLoading(false);
    }
  }, []);

  useEffect(() => {
    const cid = campaign?.campaign_id;
    if (!cid) {
      setScenario(null);
      setEditingScenario(false);
      return;
    }
    void loadScenario(cid);
  }, [campaign?.campaign_id, loadScenario]);

  const openScenarioEditor = () => {
    if (!campaign) return;
    setScenarioError(null);
    setDraftScenario({
      title: scenario?.title || campaign.name,
      description: scenario?.description || '',
      learner_brief: scenario?.learner_brief || '',
      ai_role: scenario?.ai_role && !/-[0-9a-f]{4,}/i.test(scenario.ai_role) ? scenario.ai_role : 'AI Voice Agent',
      user_role: scenario?.user_role || 'Team Member / Caller',
      ai_personality: scenario?.ai_personality || '',
      simulation_rules: scenario?.simulation_rules || '',
      evaluation_criteria: scenario?.evaluation_criteria || [],
      difficulty: (scenario?.difficulty as 'Easy' | 'Medium' | 'Hard') || 'Medium',
      tone: scenario?.tone || 'Neutral',
      max_duration_minutes: scenario?.max_duration_minutes || 10,
    });
    setEditingScenario(true);
  };

  const handleSaveScenario = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!campaign || !draftScenario || savingScenario) return;
    setSavingScenario(true);
    setScenarioError(null);
    try {
      const saved = await saveCampaignScenario(campaign.campaign_id, draftScenario);
      setScenario(saved);
      setEditingScenario(false);
    } catch (err) {
      setScenarioError(err instanceof Error ? err.message : 'Failed to save scenario.');
    } finally {
      setSavingScenario(false);
    }
  };

  const handleDeleteScenario = async () => {
    if (!campaign || !scenario?.scenario_id || deletingScenario) return;
    setDeletingScenario(true);
    setScenarioError(null);
    try {
      await deleteCampaignScenario(campaign.campaign_id);
      setEditingScenario(false);
      await loadScenario(campaign.campaign_id);
    } catch (err) {
      setScenarioError(err instanceof Error ? err.message : 'Failed to delete scenario.');
    } finally {
      setDeletingScenario(false);
    }
  };

  if (loading) {
    return (
      <div className="p-6 max-w-5xl mx-auto">
        <button
          onClick={onBack}
          className="inline-flex items-center gap-2 text-sm text-slate-600 hover:text-slate-900 mb-6"
        >
          <ArrowLeft className="w-4 h-4" />
          Back to Outbound Campaigns
        </button>
        <div className="bg-white rounded-xl border border-slate-200 p-12 flex flex-col items-center justify-center gap-3">
          <div className="w-8 h-8 border-2 border-blue-600 border-t-transparent rounded-full animate-spin" />
          <p className="text-sm text-slate-500">Loading campaign details...</p>
        </div>
      </div>
    );
  }

  if (error || !campaign) {
    return (
      <div className="p-6 max-w-5xl mx-auto">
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
  const retryRows = renderRetryRows(campaign.retry_config || {});

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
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
        {/* Working Window & Days */}
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Calendar className="w-4 h-4 text-slate-500" />
            Working Window &amp; Days
          </div>
          {schedule ? (
            <dl className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-sm">
              <div>
                <dt className="text-xs text-slate-500">Timezone</dt>
                <dd className="text-slate-800 mt-0.5">{schedule.timezone || '—'}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Working Window</dt>
                <dd className="text-slate-800 mt-0.5">
                  {schedule.allowed_start_time && schedule.allowed_end_time
                    ? `${schedule.allowed_start_time} – ${schedule.allowed_end_time}`
                    : '—'}
                </dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">Start Date</dt>
                <dd className="text-slate-800 mt-0.5">{formatTimestamp(campaign.start_timestamp)}</dd>
              </div>
              <div>
                <dt className="text-xs text-slate-500">End Date</dt>
                <dd className="text-slate-800 mt-0.5">{formatTimestamp(campaign.end_timestamp)}</dd>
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
            <p className="text-sm text-slate-500">No schedule configuration set for this campaign.</p>
          )}
        </section>

        {/* Retries */}
        <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Clock className="w-4 h-4 text-slate-500" />
            Retries
          </div>
          {retryRows.length > 0 ? (
            <dl className="divide-y divide-slate-100 text-sm">
              {retryRows.map((row) => (
                <div key={row.label} className="py-2 first:pt-0 last:pb-0 flex items-center justify-between gap-4">
                  <dt className="text-xs font-medium text-slate-500">{row.label}</dt>
                  <dd className="text-xs text-slate-800 text-right">{row.value}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="text-sm text-slate-500">No retry configuration set for this campaign.</p>
          )}
        </section>
      </div>

      {/* Scenario & Simulation Rules (set by Developer) */}
      <section className="bg-white rounded-xl border border-slate-200 p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
            <MessageSquare className="w-4 h-4 text-slate-500" />
            Scenario &amp; Simulation Rules
            {scenario?.scenario_id && scenario.difficulty && (
              <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-amber-50 text-amber-700 border border-amber-200">
                {scenario.difficulty} Difficulty
              </span>
            )}
          </div>
          {isDeveloper && !editingScenario && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={openScenarioEditor}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <Edit3 className="w-3.5 h-3.5" />
                {scenario?.scenario_id ? 'Edit Scenario & Rules' : 'Configure Scenario & Rules'}
              </button>
              {scenario?.scenario_id && (
                <button
                  type="button"
                  disabled={deletingScenario}
                  onClick={() => void handleDeleteScenario()}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-red-200 bg-white text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  {deletingScenario ? 'Deleting...' : 'Delete'}
                </button>
              )}
            </div>
          )}
        </div>

        {scenarioError && (
          <div className="rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">
            {scenarioError}
          </div>
        )}

        {editingScenario && draftScenario ? (
          <form onSubmit={handleSaveScenario} className="space-y-4 border-t border-slate-100 pt-4">
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Title</label>
                <input
                  type="text"
                  required
                  value={draftScenario.title}
                  onChange={(e) => setDraftScenario({ ...draftScenario, title: e.target.value })}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Difficulty</label>
                <select
                  value={draftScenario.difficulty}
                  onChange={(e) =>
                    setDraftScenario({
                      ...draftScenario,
                      difficulty: e.target.value as 'Easy' | 'Medium' | 'Hard',
                    })
                  }
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 text-sm bg-white"
                >
                  <option value="Easy">Easy</option>
                  <option value="Medium">Medium</option>
                  <option value="Hard">Hard</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">Tone</label>
                <input
                  type="text"
                  value={draftScenario.tone}
                  onChange={(e) => setDraftScenario({ ...draftScenario, tone: e.target.value })}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 text-sm"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">AI Partner Plays</label>
                <input
                  type="text"
                  value={draftScenario.ai_role}
                  onChange={(e) => setDraftScenario({ ...draftScenario, ai_role: e.target.value })}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-600 mb-1">You Play As</label>
                <input
                  type="text"
                  value={draftScenario.user_role}
                  onChange={(e) => setDraftScenario({ ...draftScenario, user_role: e.target.value })}
                  className="w-full h-9 px-3 rounded-lg border border-slate-200 text-sm"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Scenario Description</label>
              <textarea
                rows={2}
                value={draftScenario.description || ''}
                onChange={(e) => setDraftScenario({ ...draftScenario, description: e.target.value })}
                placeholder="Describe the voice agent scenario shown to users..."
                className="w-full p-3 rounded-lg border border-slate-200 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Learner Brief</label>
              <textarea
                rows={2}
                value={draftScenario.learner_brief}
                onChange={(e) => setDraftScenario({ ...draftScenario, learner_brief: e.target.value })}
                placeholder="Optional brief or context for the participant..."
                className="w-full p-3 rounded-lg border border-slate-200 text-sm"
              />
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-600 mb-1">Simulation Rules</label>
              <textarea
                rows={4}
                value={draftScenario.simulation_rules}
                onChange={(e) => setDraftScenario({ ...draftScenario, simulation_rules: e.target.value })}
                placeholder="Enter simulation rules, guardrails, and instructions..."
                className="w-full p-3 rounded-lg border border-slate-200 text-sm"
              />
            </div>

            <div className="flex items-center justify-end gap-2">
              <button
                type="button"
                disabled={savingScenario}
                onClick={() => setEditingScenario(false)}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <X className="w-3.5 h-3.5" />
                Cancel
              </button>
              <button
                type="submit"
                disabled={savingScenario}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 text-white text-xs font-medium hover:bg-blue-700 disabled:opacity-50"
              >
                {savingScenario ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                {savingScenario ? 'Saving...' : 'Save Scenario & Rules'}
              </button>
            </div>
          </form>
        ) : scenarioLoading ? (
          <p className="text-sm text-slate-500">Loading scenario and simulation rules...</p>
        ) : scenario?.scenario_id ? (
          <div className="space-y-4 text-sm">
            {scenario.description && (
              <div>
                <h4 className="text-xs font-medium text-slate-500 mb-1">Scenario Description</h4>
                <p className="text-slate-700 whitespace-pre-wrap">{scenario.description}</p>
              </div>
            )}
            {scenario.learner_brief && (
              <div>
                <h4 className="text-xs font-medium text-slate-500 mb-1">Brief</h4>
                <p className="text-slate-700 whitespace-pre-wrap">{scenario.learner_brief}</p>
              </div>
            )}
            <div>
              <h4 className="text-xs font-medium text-slate-500 mb-1">Simulation Rules</h4>
              {scenario.simulation_rules ? (
                <p className="text-slate-700 whitespace-pre-wrap bg-slate-50 border border-slate-200 rounded-lg p-3">
                  {scenario.simulation_rules}
                </p>
              ) : (
                <p className="text-slate-500">No simulation rules configured.</p>
              )}
            </div>
            {scenario.evaluation_criteria && scenario.evaluation_criteria.length > 0 && (
              <div>
                <h4 className="text-xs font-medium text-slate-500 mb-1.5">Evaluation Criteria</h4>
                <ul className="space-y-1.5">
                  {scenario.evaluation_criteria.map((c, idx) => (
                    <li
                      key={`${c.name}-${idx}`}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-700"
                    >
                      <span className="font-semibold text-slate-900">{c.name}</span>
                      {c.description ? ` — ${c.description}` : ''}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        ) : (
          <p className="text-sm text-slate-500">
            No scenario or simulation rules have been configured for this campaign yet.
          </p>
        )}
      </section>
    </div>
  );
};
