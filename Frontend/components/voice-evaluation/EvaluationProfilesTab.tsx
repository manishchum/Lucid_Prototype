'use client';

import React, { useEffect, useState } from 'react';
import { Lock, Plus, Save, Trash2 } from 'lucide-react';
import {
  createEvaluationProfile,
  deleteEvaluationProfile,
  updateEvaluationProfile,
  type EvaluationProfileConfig,
  type MetricRuleConfig,
} from '@/lib/voice/evaluations-api';
import { formatMetricName } from './eval-ui-helpers';

interface EvaluationProfilesTabProps {
  defaultProfile: EvaluationProfileConfig | null;
  profiles: EvaluationProfileConfig[];
  loading: boolean;
  onProfilesChanged?: () => void;
}

function buildInitialMetrics(profile: EvaluationProfileConfig | null): MetricRuleConfig[] {
  if (profile?.metrics_config && profile.metrics_config.length > 0) {
    return profile.metrics_config;
  }
  const thresholds = profile?.thresholds || {};
  return Object.entries(thresholds).map(([metric_name, threshold]) => ({
    metric_name,
    display_name: formatMetricName(metric_name),
    is_active: true,
    enabled: true,
    evaluator_type: metric_name === 'background_noise' ? 'audio' : 'llm_transcript',
    prompt: '',
    threshold,
    blocking: metric_name !== 'background_noise',
    severity_on_fail: metric_name === 'guardrail_compliance' ? 'high' : 'medium',
    failure_category: 'custom_rule_violation',
  }));
}

export function EvaluationProfilesTab({
  defaultProfile,
  profiles,
  loading,
  onProfilesChanged,
}: EvaluationProfilesTabProps) {
  const [selectedId, setSelectedId] = useState<string>('new');
  const [name, setName] = useState('custom_voice_profile');
  const [version, setVersion] = useState('1.0.0');
  const [metrics, setMetrics] = useState<MetricRuleConfig[]>([]);
  const [saving, setSaving] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    if (profiles.length > 0 && selectedId === 'new') {
      const first = profiles[0];
      setSelectedId(first.id || 'new');
      setName(first.name);
      setVersion(first.version);
      setMetrics(buildInitialMetrics(first));
    } else if (selectedId === 'new' && defaultProfile) {
      setName('custom_voice_profile');
      setVersion('1.0.0');
      setMetrics(buildInitialMetrics(defaultProfile));
    }
  }, [profiles, defaultProfile, selectedId]);

  const handleSelectProfile = (id: string) => {
    setStatusMsg(null);
    setErrorMsg(null);
    setSelectedId(id);
    if (id === 'new') {
      setName('custom_voice_profile');
      setVersion('1.0.0');
      setMetrics(buildInitialMetrics(defaultProfile));
      return;
    }
    const found = profiles.find((p) => p.id === id);
    if (found) {
      setName(found.name);
      setVersion(found.version);
      setMetrics(buildInitialMetrics(found));
    }
  };

  const updateRule = (idx: number, patch: Partial<MetricRuleConfig>) => {
    setMetrics((prev) => prev.map((m, i) => (i === idx ? { ...m, ...patch } : m)));
  };

  const handleAddRule = () => {
    setMetrics((prev) => [
      ...prev,
      {
        metric_name: `custom_rule_${prev.length + 1}`,
        display_name: `Custom Rule ${prev.length + 1}`,
        enabled: true,
        evaluator_type: 'llm_transcript',
        prompt: 'Evaluate whether the agent followed this rule accurately and politely.',
        threshold: 0.7,
        blocking: true,
        severity_on_fail: 'medium',
        failure_category: 'custom_rule_violation',
      },
    ]);
  };

  const handleRemoveRule = (idx: number) => {
    setMetrics((prev) => prev.filter((_, i) => i !== idx));
  };

  const handleSave = async () => {
    if (!name.trim()) {
      setErrorMsg('Profile name is required.');
      return;
    }
    setSaving(true);
    setStatusMsg(null);
    setErrorMsg(null);
    try {
      const thresholds: Record<string, number> = {};
      for (const m of metrics) {
        thresholds[m.metric_name] = m.threshold;
      }
      const base =
        (selectedId !== 'new' ? profiles.find((p) => p.id === selectedId) : null) || defaultProfile;
      const payload: EvaluationProfileConfig = {
        name: name.trim(),
        version: version.trim() || '1.0.0',
        agent_id: base?.agent_id ?? null,
        campaign_id: base?.campaign_id ?? null,
        agent_prompt: base?.agent_prompt ?? null,
        guardrails: base?.guardrails || [],
        required_questions: base?.required_questions || [],
        expected_flow_steps: base?.expected_flow_steps || [],
        language_requirements: base?.language_requirements ?? null,
        summary_required_fields: base?.summary_required_fields || ['call_summary'],
        thresholds,
        metrics_config: metrics,
        is_active: true,
      };

      if (selectedId !== 'new') {
        await updateEvaluationProfile(selectedId, payload);
        setStatusMsg('Profile saved to database.');
      } else {
        const res = await createEvaluationProfile(payload);
        if (res.profile?.id) setSelectedId(res.profile.id);
        setStatusMsg('New evaluation profile created in database.');
      }
      onProfilesChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save profile.');
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (selectedId === 'new') return;
    setSaving(true);
    setErrorMsg(null);
    try {
      await deleteEvaluationProfile(selectedId);
      setSelectedId('new');
      setStatusMsg('Profile deleted.');
      onProfilesChanged?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to delete profile.');
    } finally {
      setSaving(false);
    }
  };

  if (loading) {
    return (
      <div className="bg-white border border-slate-200 rounded-lg p-8 text-center text-sm text-slate-500">
        Loading evaluation profiles...
      </div>
    );
  }

  return (
    <div className="space-y-5 text-xs">
      <div className="p-4 rounded-[16px] border border-[#E2E8F0]/80 bg-white/75 backdrop-blur-[18px] text-[#64748B] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.04)]">
        Configure DB-driven evaluation rules in <code className="font-mono text-slate-800">voice_evaluation_profiles</code>.
        Turn metrics on/off, adjust thresholds, edit evaluation prompts, or add new custom rules without code changes.
      </div>

      {/* DB Profile Editor */}
      <section className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <select
              value={selectedId}
              onChange={(e) => handleSelectProfile(e.target.value)}
              className="rounded-md border border-slate-200 px-3 py-1.5 text-xs bg-white font-medium text-slate-800"
            >
              {profiles.map((p) => (
                <option key={p.id || `${p.name}-${p.version}`} value={p.id || ''}>
                  {p.name} (v{p.version})
                </option>
              ))}
              <option value="new">+ Create New DB Profile</option>
            </select>

            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Profile name"
              className="rounded-md border border-slate-200 px-2.5 py-1.5 text-xs w-48"
            />
            <input
              type="text"
              value={version}
              onChange={(e) => setVersion(e.target.value)}
              placeholder="Version"
              className="rounded-md border border-slate-200 px-2.5 py-1.5 text-xs w-24 font-mono"
            />
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleAddRule}
              className="px-3 py-1.5 rounded-md border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 font-medium inline-flex items-center gap-1"
            >
              <Plus className="w-3.5 h-3.5" /> Add Rule
            </button>
            {selectedId !== 'new' && (
              <button
                type="button"
                onClick={handleDelete}
                disabled={saving}
                className="px-2.5 py-1.5 rounded-md border border-red-200 text-red-600 hover:bg-red-50 inline-flex items-center gap-1"
              >
                <Trash2 className="w-3.5 h-3.5" />
              </button>
            )}
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="px-3.5 py-1.5 rounded-md bg-[#2563EB] hover:bg-[#1D4ED8] text-white font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <Save className="w-3.5 h-3.5" /> {saving ? 'Saving...' : 'Save Profile'}
            </button>
          </div>
        </div>

        {statusMsg && (
          <div className="p-2.5 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-700">
            {statusMsg}
          </div>
        )}
        {errorMsg && (
          <div className="p-2.5 rounded-md bg-red-50 border border-red-200 text-red-700">
            {errorMsg}
          </div>
        )}

        <div className="space-y-3">
          {metrics.map((rule, idx) => (
            <div
              key={`${rule.metric_name}-${idx}`}
              className={`p-3.5 rounded-lg border ${
                (rule.is_active ?? rule.enabled ?? true) ? 'border-slate-200 bg-white' : 'border-slate-200/60 bg-slate-50 opacity-70'
              } space-y-2.5`}
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <label className="inline-flex items-center gap-1.5 cursor-pointer font-medium text-slate-800">
                    <input
                      type="checkbox"
                      checked={rule.is_active ?? rule.enabled ?? true}
                      onChange={(e) => updateRule(idx, { is_active: e.target.checked, enabled: e.target.checked })}
                      className="rounded border-slate-300"
                    />
                    Active
                  </label>

                  <input
                    type="text"
                    value={rule.metric_name}
                    onChange={(e) =>
                      updateRule(idx, {
                        metric_name: e.target.value.toLowerCase().replace(/\s+/g, '_'),
                      })
                    }
                    placeholder="metric_key"
                    className="rounded border border-slate-200 px-2 py-1 font-mono text-xs w-44"
                  />

                  <select
                    value={rule.evaluator_type}
                    onChange={(e) =>
                      updateRule(idx, {
                        evaluator_type: e.target.value as MetricRuleConfig['evaluator_type'],
                      })
                    }
                    className="rounded border border-slate-200 px-2 py-1 text-xs bg-white"
                  >
                    <option value="llm_transcript">LLM Transcript Rule</option>
                    <option value="summary_comparison">Summary Comparison Rule</option>
                    <option value="audio">Audio Rule</option>
                  </select>
                </div>

                <div className="flex items-center gap-3">
                  <label className="flex items-center gap-1.5 text-slate-700">
                    Threshold:
                    <input
                      type="number"
                      min={0}
                      max={1}
                      step={0.05}
                      value={rule.threshold}
                      onChange={(e) =>
                        updateRule(idx, {
                          threshold: Math.min(1, Math.max(0, Number(e.target.value) || 0)),
                        })
                      }
                      className="w-16 rounded border border-slate-200 px-2 py-1 font-mono text-xs"
                    />
                  </label>

                  <label className="inline-flex items-center gap-1 text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={rule.blocking}
                      onChange={(e) => updateRule(idx, { blocking: e.target.checked })}
                      className="rounded border-slate-300"
                    />
                    Gating
                  </label>

                  <button
                    type="button"
                    onClick={() => handleRemoveRule(idx)}
                    className="p-1 text-slate-400 hover:text-red-600"
                    title="Remove rule"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>

              <div>
                <textarea
                  rows={2}
                  value={rule.prompt}
                  onChange={(e) => updateRule(idx, { prompt: e.target.value })}
                  placeholder={
                    rule.evaluator_type === 'builtin'
                      ? 'Optional: leave blank to use default built-in prompt, or enter custom prompt to override from DB...'
                      : 'Enter evaluation prompt / criteria for this rule...'
                  }
                  className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs text-slate-700"
                />
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Tier 1: Global Guardrails */}
      <section className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Lock className="w-3.5 h-3.5 text-slate-500" />
            <h3 className="text-sm font-semibold text-slate-900">Global Guardrails Baseline</h3>
          </div>
          {defaultProfile && (
            <span className="font-mono text-slate-500">
              {defaultProfile.name} v{defaultProfile.version}
            </span>
          )}
        </div>

        <ul className="list-disc pl-5 space-y-1 text-slate-700">
          {(defaultProfile?.guardrails || []).map((g, i) => (
            <li key={i}>{g}</li>
          ))}
        </ul>
      </section>
    </div>
  );
}
