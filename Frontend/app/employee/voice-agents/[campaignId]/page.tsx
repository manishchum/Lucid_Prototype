"use client";

import React, { useCallback, useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import {
  AlertCircle,
  ArrowLeft,
  CheckCircle2,
  Edit3,
  Loader2,
  MessageSquare,
  PhoneCall,
  Play,
  Save,
  Sparkles,
  Target,
  Trash2,
  User,
  X,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { useAuth } from '@/contexts/auth-context';
import {
  deleteCampaignScenario,
  fetchCampaignScenario,
  saveCampaignScenario,
  startPracticeCall,
  type PracticeCallStartResponse,
  type VoiceScenarioRecord,
  type VoiceScenarioUpsertInput,
} from '@/lib/voice/experience-api';
import { VoiceAgentActiveCall } from '@/components/voice-agents/experience/VoiceAgentActiveCall';

function getDifficultyColor(diff: string): string {
  switch (diff.toLowerCase()) {
    case 'easy':
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    case 'hard':
      return 'bg-rose-50 text-rose-700 border-rose-200';
    default:
      return 'bg-amber-50 text-amber-700 border-amber-200';
  }
}

function normalizePhoneInput(raw: string): string | null {
  const cleaned = raw.replace(/[\s\-()]+/g, '').trim();
  if (/^\d{10}$/.test(cleaned)) return `+91${cleaned}`;
  if (/^91\d{10}$/.test(cleaned)) return `+${cleaned}`;
  if (/^\+[1-9]\d{6,14}$/.test(cleaned)) return cleaned;
  return null;
}

export default function EmployeeVoiceAgentDetailPage() {
  const params = useParams<{ campaignId: string }>();
  const router = useRouter();
  const { isDeveloper, user, employeeData, userId } = useAuth();
  const resolvedUserName =
    employeeData?.name ||
    employeeData?.full_name ||
    user?.displayName ||
    user?.email ||
    null;
  const campaignId = decodeURIComponent(params?.campaignId || '');

  const [scenario, setScenario] = useState<VoiceScenarioRecord | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  // Scenario editor (Developer only)
  const [editingScenario, setEditingScenario] = useState<boolean>(false);
  const [savingScenario, setSavingScenario] = useState<boolean>(false);
  const [deletingScenario, setDeletingScenario] = useState<boolean>(false);
  const [draftScenario, setDraftScenario] = useState<VoiceScenarioUpsertInput | null>(null);

  // Simplified Session Setup
  const [phoneNumber, setPhoneNumber] = useState<string>('');
  const [startingCall, setStartingCall] = useState<boolean>(false);
  const [callError, setCallError] = useState<string | null>(null);
  const [activeCall, setActiveCall] = useState<PracticeCallStartResponse | null>(null);

  const loadScenario = useCallback(async () => {
    if (!campaignId) return;
    setLoading(true);
    setError(null);
    try {
      const res = await fetchCampaignScenario(campaignId);
      setScenario(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Unable to load scenario.');
    } finally {
      setLoading(false);
    }
  }, [campaignId]);

  useEffect(() => {
    void loadScenario();
  }, [loadScenario]);

  const openEditor = () => {
    if (!scenario) return;
    setDraftScenario({
      title: scenario.title,
      description: scenario.description || '',
      learner_brief: scenario.learner_brief || '',
      ai_role: scenario.ai_role || 'AI Voice Agent',
      user_role: scenario.user_role || 'Team Member / Caller',
      ai_personality: scenario.ai_personality || '',
      simulation_rules: scenario.simulation_rules || '',
      evaluation_criteria: scenario.evaluation_criteria || [],
      difficulty: scenario.difficulty || 'Medium',
      tone: scenario.tone || 'Neutral',
      max_duration_minutes: scenario.max_duration_minutes || 10,
    });
    setEditingScenario(true);
  };

  const handleSaveScenario = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!draftScenario) return;
    setSavingScenario(true);
    setError(null);
    try {
      const saved = await saveCampaignScenario(campaignId, draftScenario);
      setScenario(saved);
      setEditingScenario(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to save scenario.');
    } finally {
      setSavingScenario(false);
    }
  };

  const handleDeleteScenario = async () => {
    if (!scenario?.scenario_id || deletingScenario) return;
    setDeletingScenario(true);
    setError(null);
    try {
      await deleteCampaignScenario(campaignId);
      setEditingScenario(false);
      await loadScenario();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to delete scenario.');
    } finally {
      setDeletingScenario(false);
    }
  };

  const registeredPhone = normalizePhoneInput(scenario?.user_phone || employeeData?.phone || '');

  const handleStartCall = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    if (!scenario || startingCall) return;
    setCallError(null);

    if (!registeredPhone) {
      setCallError('No valid phone number is registered on your profile. Contact your administrator.');
      return;
    }

    setStartingCall(true);
    try {
      const res = await startPracticeCall(campaignId, {
        phone_number: registeredPhone,
        confirm_call: true,
      });
      setActiveCall(res);
    } catch (err) {
      setCallError(err instanceof Error ? err.message : 'Unable to start calling session.');
    } finally {
      setStartingCall(false);
    }
  };

  if (activeCall && scenario) {
    return (
      <VoiceAgentActiveCall
        scenario={scenario}
        campaignId={campaignId}
        startResponse={activeCall}
        dialedPhone={registeredPhone || activeCall.masked_phone}
        userName={resolvedUserName}
        userId={userId}
        micStream={null}
        initialMicMuted={false}
        onExit={() => setActiveCall(null)}
      />
    );
  }

  return (
    <div className="min-h-screen bg-slate-50/60 py-6 sm:py-10">
      <div className="container mx-auto px-4 max-w-6xl">
        {/* Top Bar */}
        <div className="flex items-center justify-between mb-6">
          <button
            type="button"
            onClick={() => router.push('/employee/voice-agents')}
            className="inline-flex items-center gap-2 text-slate-600 hover:text-slate-900 font-medium text-sm transition-colors py-2 px-3 rounded-lg hover:bg-slate-200/60"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Back to Voice Agents</span>
          </button>

          <div className="flex items-center gap-3">
            {isDeveloper && scenario && !editingScenario && (
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={openEditor}
                  className="rounded-lg border-slate-200 gap-1.5 text-xs"
                >
                  <Edit3 className="w-3.5 h-3.5" />
                  {scenario.scenario_id ? 'Edit Scenario' : 'Configure Scenario'}
                </Button>
                {scenario.scenario_id && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={deletingScenario}
                    onClick={() => void handleDeleteScenario()}
                    className="rounded-lg border-red-200 text-red-600 hover:bg-red-50 gap-1.5 text-xs"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                    {deletingScenario ? 'Deleting...' : 'Delete'}
                  </Button>
                )}
              </div>
            )}
            <div className="flex items-center gap-2 text-xs text-slate-500 font-medium">
              <span
                className={`w-2 h-2 rounded-full ${
                  scenario?.is_call_ready ? 'bg-emerald-500 animate-pulse' : 'bg-slate-300'
                }`}
              />
              {scenario?.is_call_ready ? 'Voice Agent Ready' : 'Voice Agent Setup'}
            </div>
          </div>
        </div>

        {loading ? (
          <div className="bg-white rounded-2xl p-8 border border-slate-200/80 shadow-sm animate-pulse space-y-4">
            <div className="h-6 w-1/3 bg-slate-100 rounded" />
            <div className="h-4 w-2/3 bg-slate-100 rounded" />
            <div className="h-40 w-full bg-slate-100 rounded-xl" />
          </div>
        ) : error && !scenario ? (
          <div className="bg-red-50 border border-red-200 rounded-2xl p-6 flex items-start gap-3">
            <AlertCircle className="w-5 h-5 text-red-600 shrink-0 mt-0.5" />
            <div className="flex-1">
              <h2 className="text-sm font-semibold text-red-900">Unable to load scenario</h2>
              <p className="text-sm text-red-700 mt-1">{error}</p>
            </div>
            <Button type="button" onClick={() => void loadScenario()} className="bg-red-600 text-white">
              Retry
            </Button>
          </div>
        ) : scenario ? (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-start">
            {/* Left Column: Scenario, Roles & Rules (7 Cols) */}
            <div className="lg:col-span-7 space-y-6">
              {editingScenario && draftScenario ? (
                <form
                  onSubmit={handleSaveScenario}
                  className="bg-white rounded-2xl p-6 sm:p-7 border border-purple-200 shadow-sm space-y-4"
                >
                  <div className="flex items-center justify-between">
                    <h2 className="text-base font-bold text-slate-900">
                      Configure Voice Agent Scenario
                    </h2>
                    <button
                      type="button"
                      onClick={() => setEditingScenario(false)}
                      className="p-1 text-slate-400 hover:text-slate-700"
                    >
                      <X className="w-4 h-4" />
                    </button>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">Title</label>
                      <input
                        type="text"
                        value={draftScenario.title}
                        onChange={(e) => setDraftScenario({ ...draftScenario, title: e.target.value })}
                        required
                        className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl"
                      />
                    </div>
                    <div className="grid grid-cols-2 gap-2">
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
                          className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl bg-white"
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
                          className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl"
                        />
                      </div>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">AI Partner Plays</label>
                      <input
                        type="text"
                        value={draftScenario.ai_role}
                        onChange={(e) => setDraftScenario({ ...draftScenario, ai_role: e.target.value })}
                        className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl"
                      />
                    </div>
                    <div>
                      <label className="block text-xs font-medium text-slate-600 mb-1">You Play As</label>
                      <input
                        type="text"
                        value={draftScenario.user_role}
                        onChange={(e) => setDraftScenario({ ...draftScenario, user_role: e.target.value })}
                        className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl"
                      />
                    </div>
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">
                      Scenario Brief &amp; Description
                    </label>
                    <textarea
                      rows={3}
                      value={draftScenario.learner_brief}
                      onChange={(e) => setDraftScenario({ ...draftScenario, learner_brief: e.target.value })}
                      placeholder="Describe the full scenario context and what happens during the call..."
                      className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl"
                    />
                  </div>

                  <div>
                    <label className="block text-xs font-medium text-slate-600 mb-1">
                      Simulation Rules &amp; Evaluation Criteria
                    </label>
                    <textarea
                      rows={4}
                      value={draftScenario.simulation_rules}
                      onChange={(e) => setDraftScenario({ ...draftScenario, simulation_rules: e.target.value })}
                      placeholder="Write simulation rules, pass/fail criteria, and key talking points..."
                      className="w-full px-3 py-2 text-sm border border-slate-200 rounded-xl"
                    />
                  </div>

                  {error && <p className="text-xs text-rose-600">{error}</p>}

                  <div className="flex justify-end gap-2">
                    <Button type="button" variant="outline" onClick={() => setEditingScenario(false)}>
                      Cancel
                    </Button>
                    <Button type="submit" disabled={savingScenario} className="bg-purple-600 text-white gap-1.5">
                      {savingScenario ? <Loader2 className="w-4 h-4 animate-spin" /> : <Save className="w-4 h-4" />}
                      Save Scenario
                    </Button>
                  </div>
                </form>
              ) : (
                <>
                  {/* Scenario Header Card */}
                  <div className="bg-white rounded-2xl p-6 sm:p-7 border border-slate-200/80 shadow-sm">
                    <div className="flex flex-wrap items-center gap-2.5 mb-3">
                      <span
                        className={`px-3 py-1 rounded-full text-xs font-semibold border ${getDifficultyColor(
                          scenario.difficulty
                        )}`}
                      >
                        {scenario.difficulty} Difficulty
                      </span>
                      <span className="px-3 py-1 rounded-full text-xs font-semibold bg-purple-50 text-purple-700 border border-purple-200">
                        {scenario.tone} Tone
                      </span>
                      <span className="px-3 py-1 rounded-full text-xs font-semibold bg-blue-50 text-blue-700 border border-blue-200">
                        Voice Agent Scenario
                      </span>
                    </div>

                    <h1 className="text-2xl sm:text-3xl font-bold text-slate-900 tracking-tight mb-3">
                      {scenario.title}
                    </h1>

                    <p className="text-slate-600 text-sm sm:text-base leading-relaxed">
                      {scenario.description ||
                        'Practice your real-time voice communication skills with this AI agent scenario.'}
                    </p>
                  </div>

                  {/* Simulation Roles Card */}
                  <div className="bg-white rounded-2xl p-6 sm:p-7 border border-slate-200/80 shadow-sm">
                    <h2 className="text-sm font-bold uppercase tracking-wider text-slate-400 mb-4 flex items-center gap-2">
                      <Target className="w-4 h-4 text-purple-600" />
                      Simulation Roles
                    </h2>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div className="p-4 rounded-xl bg-gradient-to-br from-purple-50/70 to-indigo-50/70 border border-purple-100 flex items-start gap-3.5">
                        <div className="w-10 h-10 rounded-xl bg-purple-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                          <Sparkles className="w-5 h-5" />
                        </div>
                        <div>
                          <span className="text-[11px] font-bold uppercase tracking-wider text-purple-600">
                            AI Partner Plays
                          </span>
                          <h3 className="font-bold text-slate-900 text-base mt-0.5">
                            {scenario.ai_role && !/-[0-9a-f]{4,}/i.test(scenario.ai_role)
                              ? scenario.ai_role
                              : 'AI Voice Agent'}
                          </h3>
                          <p className="text-xs text-slate-500 mt-1">
                            Mode: <span className="font-medium text-slate-700">{scenario.tone}</span>
                          </p>
                        </div>
                      </div>

                      <div className="p-4 rounded-xl bg-gradient-to-br from-emerald-50/70 to-teal-50/70 border border-emerald-100 flex items-start gap-3.5">
                        <div className="w-10 h-10 rounded-xl bg-emerald-600 text-white flex items-center justify-center shrink-0 shadow-sm">
                          <User className="w-5 h-5" />
                        </div>
                        <div>
                          <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-600">
                            You Play As
                          </span>
                          <h3 className="font-bold text-slate-900 text-base mt-0.5">
                            {scenario.user_role}
                          </h3>
                          <p className="text-xs text-slate-500 mt-1">
                            Target:{' '}
                            <span className="font-medium text-slate-700">
                              Clear &amp; Empathetic Response
                            </span>
                          </p>
                        </div>
                      </div>
                    </div>
                  </div>

                  {/* Scenario, Simulation Rules & Criteria Box */}
                  <div className="bg-white rounded-2xl p-6 sm:p-7 border border-slate-200/80 shadow-sm">
                    <h2 className="text-sm font-bold uppercase tracking-wider text-slate-400 mb-4 flex items-center gap-2">
                      <MessageSquare className="w-4 h-4 text-purple-600" />
                      Scenario, Simulation Rules &amp; Criteria
                    </h2>

                    <div className="p-5 rounded-xl bg-slate-50 border border-slate-200/70 text-slate-700 text-sm leading-relaxed whitespace-pre-line">
                      {scenario.learner_brief || scenario.simulation_rules
                        ? [scenario.learner_brief, scenario.simulation_rules].filter(Boolean).join('\n\n')
                        : 'No scenario rules or criteria have been configured for this voice agent yet.'}
                    </div>

                    {scenario.evaluation_criteria.length > 0 && (
                      <div className="mt-5 pt-5 border-t border-slate-100 grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
                        {scenario.evaluation_criteria.map((c, idx) => (
                          <div key={idx} className="flex items-start gap-2 text-slate-600 font-medium">
                            <CheckCircle2 className="w-4 h-4 text-emerald-500 shrink-0 mt-0.5" />
                            <span>
                              {c.name}
                              {c.weight ? ` (${c.weight}%)` : ''}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                </>
              )}
            </div>

            {/* Right Column: Simplified Calling Setup (5 Cols) */}
            <div className="lg:col-span-5 space-y-6 lg:sticky lg:top-6">
              <form
                onSubmit={handleStartCall}
                className="bg-white rounded-2xl p-6 sm:p-7 border border-slate-200/80 shadow-sm space-y-6"
              >
                <div>
                  <h2 className="text-lg font-bold text-slate-900 tracking-tight">Session Setup</h2>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Calls are placed only to the phone number registered on your profile.
                  </p>
                </div>

                <div>
                  <div className="block text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
                    Your Registered Phone Number
                  </div>
                  {registeredPhone ? (
                    <div className="w-full px-3.5 py-3 text-sm font-mono bg-slate-50 border border-slate-200 rounded-xl text-slate-800 flex items-center gap-2.5">
                      <PhoneCall className="w-4 h-4 text-purple-600 shrink-0" />
                      <span>{registeredPhone}</span>
                    </div>
                  ) : (
                    <div className="w-full px-3.5 py-3 text-xs bg-amber-50 border border-amber-200 rounded-xl text-amber-800 flex items-start gap-2">
                      <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                      <span>No phone number found in your profile. Please contact your administrator to add one before starting a call.</span>
                    </div>
                  )}
                </div>

                {callError && (
                  <div className="rounded-xl bg-rose-50 border border-rose-200 px-3.5 py-2.5 text-xs text-rose-700 flex items-start gap-2">
                    <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                    <span>{callError}</span>
                  </div>
                )}

                <div className="pt-2 space-y-3">
                  <Button
                    type="submit"
                    disabled={startingCall || !scenario.is_call_ready || !registeredPhone}
                    size="lg"
                    className="w-full py-6 text-base font-bold bg-gradient-to-r from-purple-600 via-indigo-600 to-purple-700 hover:from-purple-700 hover:to-indigo-800 text-white shadow-lg shadow-purple-500/25 rounded-xl transition-all duration-200 flex items-center justify-center gap-2 group disabled:opacity-50"
                  >
                    {startingCall ? (
                      <>
                        <Loader2 className="w-5 h-5 animate-spin" />
                        <span>Connecting...</span>
                      </>
                    ) : (
                      <>
                        <Play className="w-5 h-5 fill-current transition-transform group-hover:scale-110" />
                        <span>Start Calling Session</span>
                      </>
                    )}
                  </Button>

                  <Button
                    type="button"
                    onClick={() => router.push('/employee/voice-agents')}
                    variant="outline"
                    size="lg"
                    className="w-full border-slate-200 text-slate-700 hover:bg-slate-100 font-medium rounded-xl"
                  >
                    Cancel
                  </Button>
                </div>
              </form>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
