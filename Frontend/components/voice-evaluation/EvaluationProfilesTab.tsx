'use client';

import React, { useCallback, useEffect, useState } from 'react';
import { Check, Lock, Pencil, Plus, Trash2, X } from 'lucide-react';
import {
  createEvaluationMetric,
  deleteEvaluationMetric,
  fetchEvaluationMetrics,
  updateEvaluationMetric,
  type EvaluationProfileConfig,
  type MetricRuleConfig,
  type Severity,
} from '@/lib/voice/evaluations-api';

interface EvaluationProfilesTabProps {
  defaultProfile: EvaluationProfileConfig | null;
  profiles: EvaluationProfileConfig[];
  loading: boolean;
  onProfilesChanged?: () => void;
}

const EVALUATOR_LABELS: Record<MetricRuleConfig['evaluator_type'], string> = {
  llm_transcript: 'LLM Transcript',
  summary_comparison: 'Summary Comparison',
  audio: 'Audio',
};

const PROVIDER_LABELS: Record<string, string> = {
  '': 'Default (.env)',
  gemini: 'Gemini',
  openai: 'OpenAI',
  anthropic: 'Anthropic',
  litellm: 'LiteLLM',
};

function makeEmptyMetric(sortOrder: number): MetricRuleConfig {
  return {
    metric_name: '',
    display_name: '',
    is_active: true,
    enabled: true,
    evaluator_type: 'llm_transcript',
    prompt: '',
    threshold: 0.7,
    blocking: true,
    severity_on_fail: 'medium',
    failure_category: 'custom_rule_violation',
    sort_order: sortOrder,
    judge_provider: null,
    judge_model: null,
  };
}

export function EvaluationProfilesTab({
  defaultProfile,
  loading,
  onProfilesChanged,
}: EvaluationProfilesTabProps) {
  const [metrics, setMetrics] = useState<MetricRuleConfig[]>([]);
  const [metricsLoading, setMetricsLoading] = useState(true);
  const [editingKey, setEditingKey] = useState<string | null>(null); // metric id or '__new__'
  const [draft, setDraft] = useState<MetricRuleConfig | null>(null);
  const [confirmingDeleteId, setConfirmingDeleteId] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadMetrics = useCallback(async () => {
    setMetricsLoading(true);
    setErrorMsg(null);
    try {
      const res = await fetchEvaluationMetrics(false);
      const list = (res.metrics || []).map((m) => ({
        ...m,
        is_active: m.is_active ?? m.enabled ?? true,
        enabled: m.is_active ?? m.enabled ?? true,
      }));
      setMetrics(list);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load metrics from database.');
    } finally {
      setMetricsLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadMetrics();
  }, [loadMetrics]);

  const startAdd = () => {
    setStatusMsg(null);
    setErrorMsg(null);
    setConfirmingDeleteId(null);
    setEditingKey('__new__');
    setDraft(makeEmptyMetric(metrics.length + 1));
  };

  const startEdit = (m: MetricRuleConfig) => {
    setStatusMsg(null);
    setErrorMsg(null);
    setConfirmingDeleteId(null);
    setEditingKey(m.id || m.metric_name);
    setDraft({ ...m });
  };

  const cancelEdit = () => {
    setEditingKey(null);
    setDraft(null);
    setErrorMsg(null);
  };

  const handleConfirmSave = async () => {
    if (!draft) return;
    if (!draft.metric_name.trim() || !draft.prompt.trim()) {
      setErrorMsg('Metric Key and Evaluation Prompt are required.');
      return;
    }
    setSaving(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      const payload: MetricRuleConfig = {
        ...draft,
        metric_name: draft.metric_name.trim().toLowerCase().replace(/\s+/g, '_'),
        display_name: (draft.display_name || draft.metric_name).trim(),
        is_active: draft.is_active ?? draft.enabled ?? true,
      };
      if (editingKey === '__new__') {
        await createEvaluationMetric(payload);
        setStatusMsg(`Created metric "${payload.display_name}".`);
      } else if (draft.id) {
        await updateEvaluationMetric(draft.id, payload);
        setStatusMsg(`Updated metric "${payload.display_name}".`);
      }
      setEditingKey(null);
      setDraft(null);
      await loadMetrics();
      onProfilesChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save metric to database.');
    } finally {
      setSaving(false);
    }
  };

  const handleConfirmDelete = async (m: MetricRuleConfig) => {
    if (!m.id) return;
    setSaving(true);
    setErrorMsg(null);
    setStatusMsg(null);
    try {
      await deleteEvaluationMetric(m.id);
      setConfirmingDeleteId(null);
      setStatusMsg(`Deleted metric "${m.display_name || m.metric_name}".`);
      await loadMetrics();
      onProfilesChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to delete metric.');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] p-8 text-center text-sm text-slate-500">
        Loading evaluation configuration...
      </div>
    );
  }

  return (
    <div className="space-y-5 text-xs">
      {/* Evaluation Metrics Catalog */}
      <section className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Evaluation Metrics</h3>
            <p className="text-[11px] text-slate-500 mt-0.5">
              Stored in <code className="font-mono text-slate-700">voice_evaluation_metrics</code>. Only{' '}
              <code className="font-mono text-slate-700">Active</code> metrics are evaluated and shown in the dashboard.
            </p>
          </div>
          <button
            type="button"
            onClick={startAdd}
            disabled={editingKey === '__new__' || saving}
            className="px-3.5 py-1.5 rounded-lg bg-[#2563EB] hover:bg-[#1D4ED8] text-white font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            <Plus className="w-3.5 h-3.5" /> Add Metric
          </button>
        </div>

        {statusMsg && (
          <div className="p-2.5 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-700">
            {statusMsg}
          </div>
        )}
        {errorMsg && (
          <div className="p-2.5 rounded-lg bg-red-50 border border-red-200 text-red-700">
            {errorMsg}
          </div>
        )}

        {/* New Metric Form (only when + Add Metric is clicked) */}
        {editingKey === '__new__' && draft && (
          <MetricEditCard
            draft={draft}
            isNew
            saving={saving}
            onChange={(patch) => setDraft((prev) => (prev ? { ...prev, ...patch } : prev))}
            onCancel={cancelEdit}
            onConfirmSave={handleConfirmSave}
          />
        )}

        {metricsLoading ? (
          <div className="py-8 text-center text-slate-500">Loading metrics from database...</div>
        ) : metrics.length === 0 && editingKey !== '__new__' ? (
          <div className="py-8 text-center text-slate-500">
            No metrics configured in <code className="font-mono">voice_evaluation_metrics</code>. Click &ldquo;Add Metric&rdquo; to create one.
          </div>
        ) : (
          <div className="space-y-3">
            {metrics.map((m) => {
              const rowKey = m.id || m.metric_name;
              const isEditing = editingKey === rowKey;
              const isActive = m.is_active ?? m.enabled ?? true;
              const isConfirmingDelete = Boolean(m.id && confirmingDeleteId === m.id);

              if (isEditing && draft) {
                return (
                  <MetricEditCard
                    key={rowKey}
                    draft={draft}
                    isNew={false}
                    saving={saving}
                    onChange={(patch) => setDraft((prev) => (prev ? { ...prev, ...patch } : prev))}
                    onCancel={cancelEdit}
                    onConfirmSave={handleConfirmSave}
                  />
                );
              }

              return (
                <div
                  key={rowKey}
                  className={`rounded-[14px] border p-4 transition-colors ${
                    isActive
                      ? 'border-slate-200/90 bg-white shadow-[0_2px_10px_-4px_rgba(15,23,42,0.04)]'
                      : 'border-slate-200/60 bg-slate-50/70 opacity-75'
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1.5 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-sm font-semibold text-slate-900">
                          {m.display_name || m.metric_name}
                        </span>
                        <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 font-mono text-[11px]">
                          {m.metric_name}
                        </span>
                        {isActive ? (
                          <span className="px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 border border-emerald-200 text-[10px] font-medium">
                            Active
                          </span>
                        ) : (
                          <span className="px-2 py-0.5 rounded-full bg-slate-200/80 text-slate-600 text-[10px] font-medium">
                            Inactive
                          </span>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
                        <span>
                          Type:{' '}
                          <strong className="font-medium text-slate-700">
                            {EVALUATOR_LABELS[m.evaluator_type] || m.evaluator_type}
                          </strong>
                        </span>
                        <span>
                          Threshold:{' '}
                          <strong className="font-mono font-medium text-slate-700">
                            {Number(m.threshold).toFixed(2)}
                          </strong>
                        </span>
                        <span>
                          Judge:{' '}
                          <strong className="font-medium text-slate-700">
                            {PROVIDER_LABELS[m.judge_provider || ''] || m.judge_provider}
                            {m.judge_model ? ` (${m.judge_model})` : ''}
                          </strong>
                        </span>
                        <span>
                          Fail Severity:{' '}
                          <strong className="font-medium capitalize text-slate-700">
                            {m.severity_on_fail}
                          </strong>
                        </span>
                      </div>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      {isConfirmingDelete ? (
                        <div className="flex items-center gap-1.5 bg-red-50 border border-red-200 rounded-lg px-2.5 py-1">
                          <span className="text-[11px] text-red-700 font-medium">Delete from DB?</span>
                          <button
                            type="button"
                            onClick={() => setConfirmingDeleteId(null)}
                            disabled={saving}
                            className="px-2 py-0.5 rounded bg-white border border-slate-200 text-slate-700 hover:bg-slate-50 text-[11px]"
                          >
                            Cancel
                          </button>
                          <button
                            type="button"
                            onClick={() => handleConfirmDelete(m)}
                            disabled={saving}
                            className="px-2 py-0.5 rounded bg-red-600 text-white hover:bg-red-700 text-[11px] font-medium disabled:opacity-50"
                          >
                            {saving ? 'Deleting...' : 'Confirm'}
                          </button>
                        </div>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => startEdit(m)}
                            disabled={saving}
                            className="px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 font-medium inline-flex items-center gap-1.5"
                          >
                            <Pencil className="w-3.5 h-3.5" /> Edit
                          </button>
                          {m.id && (
                            <button
                              type="button"
                              onClick={() => {
                                setConfirmingDeleteId(m.id!);
                                cancelEdit();
                              }}
                              disabled={saving}
                              className="px-2.5 py-1.5 rounded-lg border border-red-200/80 bg-white hover:bg-red-50 text-red-600 font-medium inline-flex items-center gap-1"
                              title="Delete metric"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </>
                      )}
                    </div>
                  </div>

                  <p className="mt-3 text-xs text-slate-600 leading-relaxed whitespace-pre-line bg-slate-50/70 rounded-lg border border-slate-100 px-3 py-2.5">
                    {m.prompt}
                  </p>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Global Guardrails Baseline (Read-Only Reference) */}
      {defaultProfile && (
        <section className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-3">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Lock className="w-3.5 h-3.5 text-slate-500" />
              <h3 className="text-sm font-semibold text-slate-900">Global Guardrails Baseline</h3>
            </div>
            <span className="font-mono text-slate-500">
              {defaultProfile.name} v{defaultProfile.version}
            </span>
          </div>
          <ul className="space-y-1.5 text-slate-700 list-disc pl-5">
            {defaultProfile.guardrails.map((g, i) => (
              <li key={i}>{g}</li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function MetricEditCard({
  draft,
  isNew,
  saving,
  onChange,
  onCancel,
  onConfirmSave,
}: {
  draft: MetricRuleConfig;
  isNew: boolean;
  saving: boolean;
  onChange: (patch: Partial<MetricRuleConfig>) => void;
  onCancel: () => void;
  onConfirmSave: () => void;
}) {
  const isActive = draft.is_active ?? draft.enabled ?? true;
  return (
    <div className="rounded-[14px] border-2 border-[#2563EB]/40 bg-blue-50/20 p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2.5">
          <span className="text-sm font-semibold text-slate-900">
            {isNew ? 'New Evaluation Metric' : `Editing: ${draft.display_name || draft.metric_name}`}
          </span>
          <label className="inline-flex items-center gap-1.5 cursor-pointer px-2.5 py-1 rounded-full border border-slate-200 bg-white text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={isActive}
              onChange={(e) => onChange({ is_active: e.target.checked, enabled: e.target.checked })}
              className="rounded border-slate-300 text-[#2563EB]"
            />
            Active
          </label>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={onCancel}
            disabled={saving}
            className="px-3 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 font-medium inline-flex items-center gap-1"
          >
            <X className="w-3.5 h-3.5" /> Cancel
          </button>
          <button
            type="button"
            onClick={onConfirmSave}
            disabled={saving}
            className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
          >
            <Check className="w-3.5 h-3.5" /> {saving ? 'Saving to DB...' : 'Confirm & Save'}
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Metric Key
          </span>
          <input
            type="text"
            value={draft.metric_name}
            onChange={(e) =>
              onChange({ metric_name: e.target.value.toLowerCase().replace(/\s+/g, '_') })
            }
            placeholder="e.g. conversation_flow"
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          />
        </label>

        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Display Name
          </span>
          <input
            type="text"
            value={draft.display_name || ''}
            onChange={(e) => onChange({ display_name: e.target.value })}
            placeholder="e.g. Conversation Flow"
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          />
        </label>

        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Evaluator Type
          </span>
          <select
            value={draft.evaluator_type}
            onChange={(e) =>
              onChange({ evaluator_type: e.target.value as MetricRuleConfig['evaluator_type'] })
            }
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          >
            <option value="llm_transcript">LLM Transcript</option>
            <option value="summary_comparison">Summary Comparison</option>
            <option value="audio">Audio</option>
          </select>
        </label>

        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Pass Threshold (0–1)
          </span>
          <input
            type="number"
            min={0}
            max={1}
            step={0.05}
            value={draft.threshold}
            onChange={(e) =>
              onChange({ threshold: Math.min(1, Math.max(0, Number(e.target.value) || 0)) })
            }
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          />
        </label>

        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Judge Provider
          </span>
          <select
            value={draft.judge_provider || ''}
            onChange={(e) => onChange({ judge_provider: e.target.value || null })}
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          >
            <option value="">Default (.env)</option>
            <option value="gemini">Gemini</option>
            <option value="openai">OpenAI</option>
            <option value="anthropic">Anthropic</option>
            <option value="litellm">LiteLLM</option>
          </select>
        </label>

        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Judge Model
          </span>
          <input
            type="text"
            value={draft.judge_model || ''}
            onChange={(e) => onChange({ judge_model: e.target.value || null })}
            placeholder="Default model"
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          />
        </label>

        <label className="block space-y-1">
          <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
            Severity on Fail
          </span>
          <select
            value={draft.severity_on_fail}
            onChange={(e) => onChange({ severity_on_fail: e.target.value as Severity })}
            className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:outline-none focus:border-[#2563EB]"
          >
            <option value="critical">Critical</option>
            <option value="high">High</option>
            <option value="medium">Medium</option>
            <option value="low">Low</option>
          </select>
        </label>
      </div>

      <label className="block space-y-1">
        <span className="block text-[11px] font-medium uppercase tracking-wider text-slate-500">
          Evaluation Prompt
        </span>
        <textarea
          rows={5}
          value={draft.prompt}
          onChange={(e) => onChange({ prompt: e.target.value })}
          placeholder="Enter evaluation prompt..."
          className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs leading-relaxed text-slate-800 focus:outline-none focus:border-[#2563EB]"
        />
      </label>
    </div>
  );
}
