'use client';

import React, { useEffect, useState } from 'react';
import { CheckCircle2, Loader2, Play, RefreshCw, X, XCircle } from 'lucide-react';
import {
  fetchEvaluationRunDetail,
  previewEvaluationBatch,
  triggerEvaluationRun,
  type BatchPreviewResponse,
  type EvaluationProfileConfig,
  type EvaluationRunRecord,
  type EvaluationSelectionMode,
} from '@/lib/voice/evaluations-api';

export type EvaluationScope =
  | 'selected_calls'
  | 'selected_agent'
  | 'selected_campaign'
  | 'date_range'
  | 'previously_failed';

interface AgentOption {
  id: string;
  name: string;
}

interface CampaignOption {
  id: string;
  name: string;
  agentId?: string;
  status?: string;
}

interface RunEvaluationModalProps {
  open: boolean;
  onClose: () => void;
  agents: AgentOption[];
  campaigns: CampaignOption[];
  selectedInteractionIds: string[];
  failedInteractionIds: string[];
  dateFrom: string;
  dateTo: string;
  profiles: EvaluationProfileConfig[];
  defaultProfile: EvaluationProfileConfig | null;
  onCompleted: () => void;
}

export function RunEvaluationModal({
  open,
  onClose,
  agents,
  campaigns,
  selectedInteractionIds,
  failedInteractionIds,
  dateFrom,
  dateTo,
  profiles,
  defaultProfile,
  onCompleted,
}: RunEvaluationModalProps) {
  const [scope, setScope] = useState<EvaluationScope>(
    selectedInteractionIds.length > 0 ? 'selected_calls' : 'selected_campaign'
  );
  const [campaignId, setCampaignId] = useState<string>(campaigns[0]?.id || '');
  const [limit, setLimit] = useState<number>(30);
  const [selectionMode, setSelectionMode] = useState<EvaluationSelectionMode>('unevaluated_only');
  const [batchOffset, setBatchOffset] = useState<number>(0);
  const [sampleByPercent, setSampleByPercent] = useState<boolean>(false);
  const [samplePercent, setSamplePercent] = useState<number>(20);
  const [forceRerun, setForceRerun] = useState<boolean>(false);
  const [selectedProfileName, setSelectedProfileName] = useState<string>(
    defaultProfile?.name || 'lucid_voice_default'
  );
  const [step, setStep] = useState<'configure' | 'confirm' | 'monitoring'>('configure');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [runRecord, setRunRecord] = useState<EvaluationRunRecord | null>(null);
  const [polling, setPolling] = useState(false);
  const [preview, setPreview] = useState<BatchPreviewResponse | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);

  const availableProfiles = defaultProfile
    ? [defaultProfile, ...profiles.filter((p) => p.name !== defaultProfile.name)]
    : profiles;
  const chosenProfile =
    availableProfiles.find((p) => p.name === selectedProfileName) || defaultProfile || undefined;

  const resolvedCampaign = campaigns.find((c) => c.id === campaignId);
  const derivedAppId = resolvedCampaign?.agentId || agents[0]?.id || '';

  useEffect(() => {
    if (!open || (scope !== 'selected_campaign' && scope !== 'date_range') || !derivedAppId || !campaignId) {
      setPreview(null);
      return;
    }
    let cancelled = false;
    setPreviewLoading(true);
    previewEvaluationBatch({
      app_id: derivedAppId,
      campaign_id: campaignId,
      start_datetime: scope === 'date_range' && dateFrom ? new Date(dateFrom).toISOString() : undefined,
      end_datetime: scope === 'date_range' && dateTo ? new Date(dateTo).toISOString() : undefined,
      profile_name: chosenProfile?.name || 'lucid_voice_default',
      profile_version: chosenProfile?.version || '2.0.0',
    })
      .then((res) => {
        if (!cancelled) {
          setPreview(res);
          setBatchOffset(0);
        }
      })
      .catch(() => {
        if (!cancelled) setPreview(null);
      })
      .finally(() => {
        if (!cancelled) setPreviewLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, scope, derivedAppId, campaignId, dateFrom, dateTo, chosenProfile?.name, chosenProfile?.version]);

  if (!open) return null;

  const poolTotal =
    preview === null
      ? null
      : forceRerun || selectionMode === 'batch_offset' || selectionMode === 'latest'
      ? preview.total_eligible
      : preview.unevaluated;

  const isSamplingMode = selectionMode === 'random_sample' || selectionMode === 'even_spread';
  const computedSampleCount =
    isSamplingMode && sampleByPercent && poolTotal !== null
      ? Math.min(100, Math.max(1, Math.round((poolTotal * samplePercent) / 100)))
      : limit;

  const selectedBatch = preview?.batches.find((b) => b.offset === batchOffset) || preview?.batches[0];

  const estimatedCount =
    scope === 'selected_calls'
      ? selectedInteractionIds.length
      : scope === 'previously_failed'
      ? failedInteractionIds.length
      : selectionMode === 'batch_offset' && selectedBatch
      ? selectedBatch.limit
      : poolTotal !== null
      ? Math.min(computedSampleCount, poolTotal)
      : computedSampleCount;

  const validateAndProceed = () => {
    setError(null);
    if (scope === 'selected_calls' && selectedInteractionIds.length === 0) {
      setError('Select at least one call from the Call Evaluations table first.');
      return;
    }
    if (scope === 'previously_failed' && failedInteractionIds.length === 0) {
      setError('There are no previously failed calls in the current view.');
      return;
    }
    if (scope === 'selected_campaign' && !campaignId) {
      setError('Please select a campaign.');
      return;
    }
    if (scope === 'date_range' && !campaignId) {
      setError('Please select a campaign for the date-range batch.');
      return;
    }
    setStep('confirm');
  };

  const handleConfirmSubmit = async () => {
    if (submitting) return; // Prevent duplicate submissions
    setSubmitting(true);
    setError(null);
    try {
      const payload: Parameters<typeof triggerEvaluationRun>[0] = {
        force_rerun: forceRerun || scope === 'previously_failed',
        profile: chosenProfile,
      };
      if (scope === 'selected_calls') {
        payload.interaction_ids = selectedInteractionIds;
        if (derivedAppId) payload.app_id = derivedAppId;
      } else if (scope === 'previously_failed') {
        payload.interaction_ids = failedInteractionIds;
        if (derivedAppId) payload.app_id = derivedAppId;
      } else if (scope === 'selected_campaign') {
        if (derivedAppId) payload.app_id = derivedAppId;
        payload.campaign_id = campaignId;
        payload.selection_mode = selectionMode;
        payload.limit = selectionMode === 'batch_offset' && selectedBatch ? selectedBatch.limit : limit;
        if (selectionMode === 'batch_offset') payload.offset = batchOffset;
        if (isSamplingMode && sampleByPercent) payload.sample_percent = samplePercent;
      } else if (scope === 'date_range') {
        if (derivedAppId) payload.app_id = derivedAppId;
        payload.campaign_id = campaignId;
        payload.start_datetime = dateFrom ? new Date(dateFrom).toISOString() : undefined;
        payload.end_datetime = dateTo ? new Date(dateTo).toISOString() : undefined;
        payload.selection_mode = selectionMode;
        payload.limit = selectionMode === 'batch_offset' && selectedBatch ? selectedBatch.limit : limit;
        if (selectionMode === 'batch_offset') payload.offset = batchOffset;
        if (isSamplingMode && sampleByPercent) payload.sample_percent = samplePercent;
      } else {
        if (derivedAppId) payload.app_id = derivedAppId;
        payload.limit = limit;
      }

      const res = await triggerEvaluationRun(payload);
      setActiveRunId(res.run_id);
      setStep('monitoring');
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to queue evaluation run.');
    } finally {
      setSubmitting(false);
    }
  };

  const handleRefreshStatus = async () => {
    if (!activeRunId) return;
    setPolling(true);
    setError(null);
    try {
      const data = await fetchEvaluationRunDetail(activeRunId);
      setRunRecord(data.run);
      if (data.run.status === 'completed') {
        onCompleted();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Run status not yet available.');
    } finally {
      setPolling(false);
    }
  };

  const uiStatus = runRecord?.status || 'pending';

  return (
    <div className="fixed inset-0 z-50 bg-slate-900/40 flex items-center justify-center p-4">
      <div className="bg-white border border-slate-200 rounded-lg shadow-lg w-full max-w-lg overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-200 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-900">Run Voice Evaluation</h3>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded text-slate-400 hover:text-slate-700"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="p-5 space-y-4 text-xs">
          {error && (
            <div className="p-2.5 rounded-md bg-red-50 border border-red-200 text-red-700">
              {error}
            </div>
          )}

          {step === 'configure' && (
            <>
              <div>
                <label className="block font-medium text-slate-700 mb-1.5">Evaluation Scope</label>
                <select
                  value={scope}
                  onChange={(e) => setScope(e.target.value as EvaluationScope)}
                  className="w-full rounded-md border border-slate-200 px-3 py-2 text-xs bg-white"
                >
                  <option value="selected_calls">
                    Selected calls ({selectedInteractionIds.length} selected)
                  </option>
                  <option value="selected_campaign">Selected campaign</option>
                  <option value="date_range">Eligible calls within date range</option>
                  <option value="previously_failed">
                    Previously failed calls ({failedInteractionIds.length} in view)
                  </option>
                </select>
              </div>

              {(scope === 'selected_campaign' || scope === 'date_range') && (
                <div>
                  <label className="block font-medium text-slate-700 mb-1">Campaign</label>
                  <select
                    value={campaignId}
                    onChange={(e) => setCampaignId(e.target.value)}
                    className="w-full rounded-md border border-slate-200 px-3 py-2 text-xs bg-white"
                  >
                    <option value="">Select a campaign...</option>
                    {campaigns.map((c) => (
                      <option key={c.id} value={c.id}>
                        {c.status ? `${c.name} (${c.status.toUpperCase()})` : c.name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {(scope === 'selected_campaign' || scope === 'date_range') && (
                <div className="space-y-3">
                  {/* Live Campaign Call Count Summary */}
                  <div className="rounded-md border border-slate-200 bg-slate-50 p-3">
                    {previewLoading ? (
                      <div className="flex items-center gap-2 text-slate-500">
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        Checking total & unevaluated calls for this campaign...
                      </div>
                    ) : preview ? (
                      <div className="space-y-1.5">
                        <div className="flex items-center justify-between text-slate-700">
                          <span>
                            Total calls: <strong className="text-slate-900">{preview.total_eligible}</strong>
                          </span>
                          <span>
                            Evaluated: <strong className="text-emerald-700">{preview.already_evaluated}</strong>
                          </span>
                          <span>
                            Remaining: <strong className="text-blue-700">{preview.unevaluated}</strong>
                          </span>
                        </div>
                        {preview.total_eligible > 100 && (
                          <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-2 py-1">
                            This campaign has {preview.total_eligible} calls (max 100 per run). Choose a batch slice, unevaluated-only, or sampling below.
                          </p>
                        )}
                      </div>
                    ) : (
                      <span className="text-slate-500">
                        Select a campaign to see total &amp; unevaluated call counts.
                      </span>
                    )}
                  </div>

                  {/* Selection Mode */}
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">
                      Selection Strategy
                    </label>
                    <select
                      value={selectionMode}
                      onChange={(e) => setSelectionMode(e.target.value as EvaluationSelectionMode)}
                      className="w-full rounded-md border border-slate-200 px-3 py-2 text-xs bg-white"
                    >
                      <option value="unevaluated_only">
                        Next unevaluated calls (auto-skip evaluated)
                      </option>
                      <option value="batch_offset">
                        Specific batch (1–100, 101–200, ...)
                      </option>
                      <option value="random_sample">
                        Random sample (sampling-wise evaluation)
                      </option>
                      <option value="even_spread">
                        Evenly spread sample (across campaign timeline)
                      </option>
                      <option value="latest">
                        Most recent calls
                      </option>
                    </select>
                  </div>

                  {/* Batch picker when > 100 or batch_offset selected */}
                  {selectionMode === 'batch_offset' && preview && preview.batches.length > 0 && (
                    <div>
                      <label className="block font-medium text-slate-700 mb-1">
                        Which Batch to Run First
                      </label>
                      <select
                        value={batchOffset}
                        onChange={(e) => setBatchOffset(Number(e.target.value))}
                        className="w-full rounded-md border border-slate-200 px-3 py-2 text-xs bg-white"
                      >
                        {preview.batches.map((b) => (
                          <option key={b.batch_index} value={b.offset}>
                            {b.label} — {b.unevaluated} unevaluated, {b.already_evaluated} done
                          </option>
                        ))}
                      </select>
                    </div>
                  )}

                  {/* Count or Sampling % control */}
                  {selectionMode !== 'batch_offset' && (
                    <div>
                      <div className="flex items-center justify-between mb-1">
                        <label className="font-medium text-slate-700">
                          {isSamplingMode && sampleByPercent
                            ? `Sample %${poolTotal !== null ? ` (~${estimatedCount} of ${poolTotal} calls)` : ''}`
                            : `Calls to Evaluate${poolTotal !== null ? ` (out of ${poolTotal})` : ' (1–100)'}`}
                        </label>
                        {isSamplingMode && (
                          <button
                            type="button"
                            onClick={() => setSampleByPercent((v) => !v)}
                            className="text-[11px] font-medium text-[#2563EB] hover:underline"
                          >
                            {sampleByPercent ? 'Switch to exact count' : 'Switch to % sample'}
                          </button>
                        )}
                      </div>

                      {isSamplingMode && sampleByPercent ? (
                        <div className="space-y-1.5">
                          <div className="flex gap-1.5">
                            {[10, 20, 25, 50].map((pct) => (
                              <button
                                key={pct}
                                type="button"
                                onClick={() => setSamplePercent(pct)}
                                className={`px-2.5 py-1 rounded border text-[11px] font-medium ${
                                  samplePercent === pct
                                    ? 'bg-blue-50 border-blue-500 text-blue-700'
                                    : 'border-slate-200 text-slate-600 hover:bg-slate-50'
                                }`}
                              >
                                {pct}%
                              </button>
                            ))}
                            <input
                              type="number"
                              min={1}
                              max={100}
                              value={samplePercent}
                              onChange={(e) =>
                                setSamplePercent(Math.min(100, Math.max(1, Number(e.target.value) || 10)))
                              }
                              className="w-20 rounded-md border border-slate-200 px-2 py-1 text-xs"
                            />
                          </div>
                        </div>
                      ) : (
                        <div className="space-y-1.5">
                          <div className="flex gap-1.5">
                            {[10, 25, 50, 100].map((preset) => (
                              <button
                                key={preset}
                                type="button"
                                onClick={() => setLimit(preset)}
                                className={`px-2.5 py-1 rounded border text-[11px] font-medium ${
                                  limit === preset
                                    ? 'bg-blue-50 border-blue-500 text-blue-700'
                                    : 'border-slate-200 text-slate-600 hover:bg-slate-50'
                                }`}
                              >
                                {preset}
                              </button>
                            ))}
                            <input
                              type="number"
                              min={1}
                              max={100}
                              value={limit}
                              onChange={(e) =>
                                setLimit(Math.min(100, Math.max(1, Number(e.target.value) || 30)))
                              }
                              className="w-24 rounded-md border border-slate-200 px-2 py-1 text-xs"
                            />
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )}

              <div>
                <label className="block font-medium text-slate-700 mb-1">Evaluation Profile</label>
                <select
                  value={selectedProfileName}
                  onChange={(e) => setSelectedProfileName(e.target.value)}
                  className="w-full rounded-md border border-slate-200 px-3 py-2 text-xs bg-white"
                >
                  {availableProfiles.map((p) => (
                    <option key={`${p.name}-${p.version}`} value={p.name}>
                      {p.name} (v{p.version})
                    </option>
                  ))}
                </select>
              </div>

              <label className="flex items-center gap-2 text-slate-700 pt-1">
                <input
                  type="checkbox"
                  checked={forceRerun}
                  onChange={(e) => setForceRerun(e.target.checked)}
                  className="rounded border-slate-300"
                />
                Force re-evaluation of already evaluated calls
              </label>
            </>
          )}

          {step === 'confirm' && (
            <div className="space-y-3">
              <p className="text-slate-600">
                Confirm the asynchronous DeepEval job configuration below:
              </p>
              <dl className="grid grid-cols-2 gap-2.5 p-3 rounded-lg border border-slate-200 bg-slate-50/50">
                <div>
                  <dt className="text-slate-500">Scope</dt>
                  <dd className="font-medium text-slate-900 mt-0.5">
                    {scope.replace(/_/g, ' ')}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Calls to Evaluate</dt>
                  <dd className="font-medium text-slate-900 mt-0.5">
                    {scope === 'selected_calls' || scope === 'previously_failed'
                      ? `${estimatedCount} exact`
                      : preview
                      ? `${estimatedCount} of ${poolTotal ?? preview.total_eligible} (${selectionMode.replace(/_/g, ' ')})`
                      : `Up to ${estimatedCount}`}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Campaign</dt>
                  <dd className="font-medium text-slate-900 mt-0.5">
                    {resolvedCampaign?.name || 'From selection'}
                  </dd>
                </div>
                <div>
                  <dt className="text-slate-500">Profile & Evaluator</dt>
                  <dd className="font-medium text-slate-900 mt-0.5">
                    {chosenProfile?.name || 'lucid_voice_default'} (v{chosenProfile?.version || '2.0.0'})
                  </dd>
                </div>
              </dl>
            </div>
          )}

          {step === 'monitoring' && (
            <div className="space-y-3">
              <div className="p-4 rounded-lg border border-slate-200 bg-slate-50/50 flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  {uiStatus === 'completed' ? (
                    <CheckCircle2 className="w-5 h-5 text-emerald-600" />
                  ) : uiStatus === 'failed' ? (
                    <XCircle className="w-5 h-5 text-red-600" />
                  ) : (
                    <Loader2 className="w-5 h-5 text-[#2563EB] animate-spin" />
                  )}
                  <div>
                    <div className="font-semibold text-slate-900 capitalize">
                      Status: {uiStatus === 'pending' ? 'Queued' : uiStatus}
                    </div>
                    <div className="text-[11px] font-mono text-slate-500">Run ID: {activeRunId}</div>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={handleRefreshStatus}
                  disabled={polling}
                  className="px-2.5 py-1.5 rounded-md border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 inline-flex items-center gap-1"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${polling ? 'animate-spin' : ''}`} />
                  Refresh
                </button>
              </div>

              {runRecord && (
                <div className="grid grid-cols-3 gap-2 text-center p-2.5 rounded border border-slate-200">
                  <div>
                    <div className="text-slate-500">Total</div>
                    <div className="font-semibold text-slate-900">{runRecord.total_interactions}</div>
                  </div>
                  <div>
                    <div className="text-slate-500">Completed</div>
                    <div className="font-semibold text-slate-900">
                      {runRecord.completed_interactions}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-500">Passed</div>
                    <div className="font-semibold text-emerald-700">
                      {runRecord.passed_interactions}
                    </div>
                  </div>
                </div>
              )}
            </div>
          )}
        </div>

        <div className="px-5 py-3 border-t border-slate-200 bg-slate-50/50 flex items-center justify-end gap-2">
          {step === 'configure' && (
            <>
              <button
                type="button"
                onClick={onClose}
                className="px-3 py-1.5 rounded-md border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={validateAndProceed}
                className="px-3.5 py-1.5 rounded-md bg-[#2563EB] hover:bg-blue-700 text-white text-xs font-medium"
              >
                Review & Confirm
              </button>
            </>
          )}
          {step === 'confirm' && (
            <>
              <button
                type="button"
                onClick={() => setStep('configure')}
                className="px-3 py-1.5 rounded-md border border-slate-200 bg-white text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Back
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={handleConfirmSubmit}
                className="px-3.5 py-1.5 rounded-md bg-[#2563EB] hover:bg-blue-700 text-white text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
              >
                <Play className="w-3.5 h-3.5" />
                {submitting ? 'Submitting...' : 'Start Evaluation'}
              </button>
            </>
          )}
          {step === 'monitoring' && (
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-1.5 rounded-md bg-[#2563EB] hover:bg-blue-700 text-white text-xs font-medium"
            >
              Done
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
