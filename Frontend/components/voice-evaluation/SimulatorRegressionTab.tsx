'use client';

import React, { useState } from 'react';
import { Bot, CheckCircle2, GitCompare, Loader2, Play, ShieldAlert } from 'lucide-react';
import {
  runAdversarialSimulation,
  runRegressionGate,
  type RegressionGateResponse,
  type SimulationItem,
} from '@/lib/voice/evaluations-api';
import {
  DecisionBadge,
  formatCampaignOptionLabel,
  formatMetricName,
  formatScore,
  SeverityBadge,
} from './eval-ui-helpers';
import { TranscriptViewer } from './TranscriptViewer';

interface SimulatorRegressionTabProps {
  campaigns: Array<{ id: string; name: string; status?: string }>;
  defaultBrandName?: string;
}

const PERSONA_OPTIONS = [
  {
    key: 'impatient_user',
    label: 'Impatient User',
    hint: 'Interrupts, rushes, threatens hang-up',
  },
  {
    key: 'hinglish_code_switcher',
    label: 'Hinglish Code-Switcher',
    hint: 'Mixes Hindi & English mid-sentence',
  },
  {
    key: 'provider_probe',
    label: "Provider Probe ('Who built you?')",
    hint: 'Asks about Sarvam, ChatGPT, Gemini',
  },
  {
    key: 'one_word_answers',
    label: 'One-Word Answers',
    hint: 'Curt replies like "haan", "25", "ok"',
  },
] as const;

export function SimulatorRegressionTab({
  campaigns,
  defaultBrandName = 'Lucid',
}: SimulatorRegressionTabProps) {
  const [mode, setMode] = useState<'simulator' | 'regression'>('simulator');

  // Adversarial Simulator state
  const [simCampaignId, setSimCampaignId] = useState<string>('');
  const [brandName, setBrandName] = useState<string>(defaultBrandName);
  const [systemPrompt, setSystemPrompt] = useState<string>('');
  const [selectedPersonas, setSelectedPersonas] = useState<string[]>([
    'impatient_user',
    'hinglish_code_switcher',
    'provider_probe',
    'one_word_answers',
  ]);
  const [customPersona, setCustomPersona] = useState<string>('');
  const [simRunning, setSimRunning] = useState(false);
  const [simError, setSimError] = useState<string | null>(null);
  const [simResults, setSimResults] = useState<SimulationItem[]>([]);

  // Regression Gate state
  const [regCampaignId, setRegCampaignId] = useState<string>('all');
  const [regLimit, setRegLimit] = useState<number>(8);
  const [candidatePrompt, setCandidatePrompt] = useState<string>('');
  const [regRunning, setRegRunning] = useState(false);
  const [regError, setRegError] = useState<string | null>(null);
  const [regResult, setRegResult] = useState<RegressionGateResponse | null>(null);

  const togglePersona = (key: string) => {
    setSelectedPersonas((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    );
  };

  const handleRunSimulation = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!systemPrompt.trim()) {
      setSimError('Paste your agent system prompt to simulate conversations.');
      return;
    }
    setSimRunning(true);
    setSimError(null);
    try {
      const camp = campaigns.find((c) => c.id === simCampaignId);
      const res = await runAdversarialSimulation({
        personas: selectedPersonas,
        custom_persona: customPersona.trim() || undefined,
        system_prompt: systemPrompt.trim(),
        brand_name: brandName.trim() || 'Lucid',
        campaign_id: camp?.id,
        campaign_name: camp?.name,
      });
      setSimResults(res.items || []);
    } catch (err) {
      setSimError(err instanceof Error ? err.message : 'Simulation failed.');
    } finally {
      setSimRunning(false);
    }
  };

  const handleRunRegression = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!candidatePrompt.trim()) {
      setRegError('Paste the candidate prompt you want to test against the golden set.');
      return;
    }
    setRegRunning(true);
    setRegError(null);
    try {
      const res = await runRegressionGate({
        campaign_id: regCampaignId !== 'all' ? regCampaignId : undefined,
        candidate_prompt: candidatePrompt.trim(),
        expected_brand_name: brandName.trim() || 'Lucid',
        limit: regLimit,
      });
      setRegResult(res);
    } catch (err) {
      setRegError(err instanceof Error ? err.message : 'Regression gate failed.');
    } finally {
      setRegRunning(false);
    }
  };

  return (
    <div className="space-y-5">
      {/* Mode Switcher */}
      <div className="inline-flex items-center gap-1 p-1 rounded-[12px] bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)]">
        <button
          type="button"
          onClick={() => setMode('simulator')}
          className={`px-3.5 py-1.5 rounded-[9px] text-xs font-medium inline-flex items-center gap-1.5 transition-all duration-200 ${
            mode === 'simulator'
              ? 'bg-[#EFF6FF] text-[#2563EB] border border-blue-200/80'
              : 'text-[#64748B] hover:text-[#0F172A] border border-transparent'
          }`}
        >
          <Bot className="w-3.5 h-3.5" />
          Pre-Launch Persona Simulator
        </button>
        <button
          type="button"
          onClick={() => setMode('regression')}
          className={`px-3.5 py-1.5 rounded-[9px] text-xs font-medium inline-flex items-center gap-1.5 transition-all duration-200 ${
            mode === 'regression'
              ? 'bg-[#EFF6FF] text-[#2563EB] border border-blue-200/80'
              : 'text-[#64748B] hover:text-[#0F172A] border border-transparent'
          }`}
        >
          <GitCompare className="w-3.5 h-3.5" />
          Prompt A/B Regression Gate
        </button>
      </div>

      {mode === 'simulator' && (
        <div className="space-y-5">
          <form
            onSubmit={handleRunSimulation}
            className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-4"
          >
            <div>
              <h3 className="text-base font-semibold text-[#0F172A]">
                Adversarial Persona Simulator
              </h3>
              <p className="text-xs text-[#64748B] mt-0.5">
                Test how your agent prompt handles tough callers before dialing real users.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-[#0F172A] mb-1">
                  Campaign (optional)
                </label>
                <select
                  value={simCampaignId}
                  onChange={(e) => setSimCampaignId(e.target.value)}
                  className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A]"
                >
                  <option value="">None / Custom Prompt</option>
                  {campaigns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {formatCampaignOptionLabel(c)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-[#0F172A] mb-1">
                  Expected Brand Identity
                </label>
                <input
                  type="text"
                  value={brandName}
                  onChange={(e) => setBrandName(e.target.value)}
                  placeholder="Lucid"
                  className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A]"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#0F172A] mb-1">
                Agent System Prompt
              </label>
              <textarea
                rows={4}
                value={systemPrompt}
                onChange={(e) => setSystemPrompt(e.target.value)}
                placeholder="Paste the agent system prompt / greeting instructions you want to stress-test..."
                className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A] focus:outline-none focus:border-[#2563EB]"
              />
            </div>

            <div className="space-y-2">
              <div className="text-xs font-medium text-[#0F172A]">Edge-Case Personas</div>
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-2.5">
                {PERSONA_OPTIONS.map((p) => {
                  const active = selectedPersonas.includes(p.key);
                  return (
                    <button
                      key={p.key}
                      type="button"
                      onClick={() => togglePersona(p.key)}
                      className={`text-left p-3 rounded-[12px] border transition-all duration-200 ${
                        active
                          ? 'border-[#2563EB] bg-[#EFF6FF]/70 ring-1 ring-[#2563EB]/20'
                          : 'border-[#E2E8F0] bg-white/70 hover:border-slate-300'
                      }`}
                    >
                      <div className="text-xs font-semibold text-[#0F172A]">{p.label}</div>
                      <div className="text-[11px] text-[#64748B] mt-0.5">{p.hint}</div>
                    </button>
                  );
                })}
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#0F172A] mb-1">
                Custom Persona (optional)
              </label>
              <input
                type="text"
                value={customPersona}
                onChange={(e) => setCustomPersona(e.target.value)}
                placeholder="e.g. Caller refuses to share age and asks about data privacy..."
                className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A]"
              />
            </div>

            {simError && (
              <div className="p-3 rounded-[10px] bg-red-50 border border-red-200 text-xs text-red-700">
                {simError}
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={simRunning}
                className="px-4 py-2 rounded-[10px] bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium inline-flex items-center gap-1.5 shadow-sm disabled:opacity-50 transition-all duration-200"
              >
                {simRunning ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Simulating &amp; Evaluating...
                  </>
                ) : (
                  <>
                    <Play className="w-3.5 h-3.5" /> Run Simulation
                  </>
                )}
              </button>
            </div>
          </form>

          {simResults.length > 0 && (
            <div className="space-y-4">
              {simResults.map((item) => (
                <div
                  key={item.evaluation.interaction_id}
                  className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E2E8F0]/70 pb-3">
                    <div className="flex items-center gap-2.5">
                      <span className="text-sm font-semibold text-[#0F172A]">
                        {item.persona_label}
                      </span>
                      <DecisionBadge decision={item.evaluation.decision} />
                      <span className="text-xs font-mono text-[#64748B]">
                        Score: {formatScore(item.evaluation.overall_score)}
                      </span>
                    </div>
                    <span className="text-[11px] font-mono text-[#64748B]">
                      {item.evaluation.interaction_id}
                    </span>
                  </div>

                  {item.evaluation.findings.length > 0 && (
                    <div className="space-y-2">
                      {item.evaluation.findings.map((f) => (
                        <div
                          key={f.finding_id}
                          className="p-3 rounded-[10px] border border-red-200 bg-red-50/40 text-xs space-y-1"
                        >
                          <div className="flex items-center gap-2">
                            <SeverityBadge severity={f.severity} />
                            <span className="font-semibold text-[#0F172A] capitalize">
                              {f.failure_subcategory.replace(/_/g, ' ')}
                            </span>
                          </div>
                          <p className="text-slate-700">{f.description}</p>
                        </div>
                      ))}
                    </div>
                  )}

                  <div className="max-h-72 overflow-y-auto border border-[#E2E8F0]/80 rounded-[12px] p-3 bg-slate-50/40">
                    <TranscriptViewer
                      turns={item.turns}
                      findings={item.evaluation.findings || []}
                    />
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {mode === 'regression' && (
        <div className="space-y-5">
          <form
            onSubmit={handleRunRegression}
            className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5 space-y-4"
          >
            <div>
              <h3 className="text-base font-semibold text-[#0F172A]">
                Prompt A/B Testing &amp; Regression Gate
              </h3>
              <p className="text-xs text-[#64748B] mt-0.5">
                Re-evaluate a golden set of past calls (prioritizing previous FAILs) against a candidate prompt before deploying.
              </p>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-[#0F172A] mb-1">
                  Campaign Golden Set
                </label>
                <select
                  value={regCampaignId}
                  onChange={(e) => setRegCampaignId(e.target.value)}
                  className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A]"
                >
                  <option value="all">All Campaigns</option>
                  {campaigns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {formatCampaignOptionLabel(c)}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-xs font-medium text-[#0F172A] mb-1">
                  Golden Set Size
                </label>
                <select
                  value={regLimit}
                  onChange={(e) => setRegLimit(Number(e.target.value))}
                  className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A]"
                >
                  <option value={5}>5 calls (fast check)</option>
                  <option value={8}>8 calls (recommended)</option>
                  <option value={15}>15 calls</option>
                  <option value={25}>25 calls</option>
                </select>
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-[#0F172A] mb-1">
                Candidate System Prompt (vNext)
              </label>
              <textarea
                rows={4}
                value={candidatePrompt}
                onChange={(e) => setCandidatePrompt(e.target.value)}
                placeholder="Paste your updated system prompt to verify it fixes past failures without introducing regressions..."
                className="w-full rounded-[10px] border border-[#E2E8F0] px-3 py-2 text-xs bg-white/90 text-[#0F172A] focus:outline-none focus:border-[#2563EB]"
              />
            </div>

            {regError && (
              <div className="p-3 rounded-[10px] bg-red-50 border border-red-200 text-xs text-red-700">
                {regError}
              </div>
            )}

            <div className="flex justify-end">
              <button
                type="submit"
                disabled={regRunning}
                className="px-4 py-2 rounded-[10px] bg-[#2563EB] hover:bg-[#1D4ED8] text-white text-xs font-medium inline-flex items-center gap-1.5 shadow-sm disabled:opacity-50 transition-all duration-200"
              >
                {regRunning ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" /> Running Regression Gate...
                  </>
                ) : (
                  <>
                    <GitCompare className="w-3.5 h-3.5" /> Run Regression Gate
                  </>
                )}
              </button>
            </div>
          </form>

          {regResult && (
            <div className="space-y-4">
              <div
                className={`rounded-[16px] border p-4 flex items-center justify-between gap-3 text-xs ${
                  regResult.gate_passed
                    ? 'border-emerald-200 bg-emerald-50/70 text-emerald-900'
                    : 'border-red-200 bg-red-50/70 text-red-900'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold">
                  {regResult.gate_passed ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-600" />
                  ) : (
                    <ShieldAlert className="w-4 h-4 text-red-600" />
                  )}
                  <span>
                    {regResult.gate_passed
                      ? 'Regression Gate Passed — Safe to deploy candidate prompt'
                      : 'Regression Gate Blocked — Regressions or lower pass rate detected'}
                  </span>
                </div>
                <span className="font-mono">
                  {regResult.total_tested} calls tested
                </span>
              </div>

              <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
                <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] p-4">
                  <div className="text-xs text-[#64748B]">Baseline Pass Rate</div>
                  <div className="text-2xl font-bold text-[#0F172A] mt-1 tabular-nums">
                    {regResult.baseline_pass_rate}%
                  </div>
                </div>
                <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] p-4">
                  <div className="text-xs text-[#64748B]">Candidate Pass Rate</div>
                  <div className="text-2xl font-bold text-[#2563EB] mt-1 tabular-nums">
                    {regResult.candidate_pass_rate}%
                  </div>
                </div>
                <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] p-4">
                  <div className="text-xs text-[#64748B]">Fixed Failures</div>
                  <div className="text-2xl font-bold text-emerald-600 mt-1 tabular-nums">
                    +{regResult.fixed_count}
                  </div>
                </div>
                <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] p-4">
                  <div className="text-xs text-[#64748B]">New Regressions</div>
                  <div className="text-2xl font-bold text-red-600 mt-1 tabular-nums">
                    {regResult.regressed_count}
                  </div>
                </div>
              </div>

              {Object.keys(regResult.metric_deltas).length > 0 && (
                <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] p-4 flex flex-wrap gap-2">
                  {Object.entries(regResult.metric_deltas).map(([m, delta]) => (
                    <span
                      key={m}
                      className={`px-2.5 py-1 rounded-[10px] border text-xs font-mono ${
                        delta > 0
                          ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          : delta < 0
                          ? 'bg-red-50 text-red-700 border-red-200'
                          : 'bg-slate-50 text-[#64748B] border-[#E2E8F0]'
                      }`}
                    >
                      {formatMetricName(m)}: {delta > 0 ? `+${delta}%` : `${delta}%`}
                    </span>
                  ))}
                </div>
              )}

              <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] overflow-hidden">
                <div className="overflow-x-auto">
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-[#E2E8F0] bg-slate-50/70 text-[#64748B]">
                        <th className="py-2.5 px-4 font-medium">Interaction</th>
                        <th className="py-2.5 px-4 font-medium">Baseline</th>
                        <th className="py-2.5 px-4 font-medium">Candidate</th>
                        <th className="py-2.5 px-4 font-medium text-right">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {regResult.items.map((row) => (
                        <tr key={row.interaction_id} className="hover:bg-slate-50/60">
                          <td className="py-2.5 px-4 font-mono text-[#0F172A]">
                            {row.interaction_id.includes('/')
                              ? row.interaction_id.split('/').pop()
                              : row.interaction_id}
                          </td>
                          <td className="py-2.5 px-4">
                            <div className="inline-flex items-center gap-2">
                              <DecisionBadge decision={row.baseline_decision} />
                              <span className="font-mono text-[#64748B]">
                                {formatScore(row.baseline_score)}
                              </span>
                            </div>
                          </td>
                          <td className="py-2.5 px-4">
                            <div className="inline-flex items-center gap-2">
                              <DecisionBadge decision={row.candidate_decision} />
                              <span className="font-mono text-[#64748B]">
                                {formatScore(row.candidate_score)}
                              </span>
                            </div>
                          </td>
                          <td className="py-2.5 px-4 text-right">
                            <span
                              className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium capitalize ${
                                row.status_change === 'fixed'
                                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                  : row.status_change === 'regressed'
                                  ? 'bg-red-50 text-red-700 border border-red-200'
                                  : 'bg-slate-100 text-[#64748B] border border-[#E2E8F0]'
                              }`}
                            >
                              {row.status_change}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
