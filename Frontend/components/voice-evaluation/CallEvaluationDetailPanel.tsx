'use client';

import React, { useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  GitCompare,
  RefreshCw,
  ShieldAlert,
  X,
  XCircle,
} from 'lucide-react';
import {
  submitCalibrationReview,
  type EvaluationDecision,
  type FailureFinding,
  type HumanMetricReviewInput,
  type HumanVerdict,
  type InteractionEvaluationDetailResponse,
  type InteractionEvaluationResult,
  type Severity,
} from '@/lib/voice/evaluations-api';
import {
  DecisionBadge,
  formatDateTime,
  formatDuration,
  formatMetricName,
  formatScore,
  parseTurnNumbers,
  ScoreBar,
  SeverityBadge,
} from './eval-ui-helpers';
import { TranscriptViewer } from './TranscriptViewer';
import { RecordingPlayer } from './RecordingPlayer';

interface CallEvaluationDetailPanelProps {
  detail: InteractionEvaluationDetailResponse | null;
  loading: boolean;
  error: string | null;
  reEvaluating: boolean;
  isReviewed?: boolean;
  onAddReview?: (evalItem: InteractionEvaluationResult) => void;
  onClose: () => void;
  onReEvaluate: (evalItem: InteractionEvaluationResult) => Promise<void>;
  onCalibrationSubmitted: () => void;
}

type DetailTab = 'evaluation' | 'transcript' | 'call_details' | 'human_review';

export function CallEvaluationDetailPanel({
  detail,
  loading,
  error,
  reEvaluating,
  isReviewed,
  onAddReview,
  onClose,
  onReEvaluate,
  onCalibrationSubmitted,
}: CallEvaluationDetailPanelProps) {
  const [activeTab, setActiveTab] = useState<DetailTab>('evaluation');
  const [highlightedTurn, setHighlightedTurn] = useState<number | null>(null);
  const [showCompare, setShowCompare] = useState(false);

  // Human review form state
  const [humanDecision, setHumanDecision] = useState<EvaluationDecision>('PASS');
  const [metricVerdicts, setMetricVerdicts] = useState<Record<string, HumanVerdict>>({});
  const [humanCategory, setHumanCategory] = useState('');
  const [humanSeverity, setHumanSeverity] = useState<Severity>('medium');
  const [humanNotes, setHumanNotes] = useState('');
  const [submittingReview, setSubmittingReview] = useState(false);
  const [reviewFeedback, setReviewFeedback] = useState<string | null>(null);

  if (!loading && !detail && !error) return null;

  const latest = detail?.latest;
  const previous = detail && detail.versions.length > 1 ? detail.versions[1] : null;

  const handleJumpToTurn = (finding: FailureFinding) => {
    const nums = parseTurnNumbers(finding.turn_reference);
    setHighlightedTurn(nums[0] ?? null);
    setActiveTab('transcript');
  };

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!latest) return;
    setSubmittingReview(true);
    setReviewFeedback(null);
    try {
      const reviews: HumanMetricReviewInput[] = latest.metric_results.map((m) => {
        const verdict: HumanVerdict = metricVerdicts[m.metric_name] || 'correct';
        let humanPassed: boolean | null = m.passed ?? null;
        if (verdict === 'incorrect') {
          humanPassed = m.passed === false ? true : false;
        } else if (verdict === 'inconclusive') {
          humanPassed = null;
        }
        return {
          metric_name: m.metric_name,
          human_verdict: verdict,
          human_passed: humanPassed,
          human_severity: humanSeverity,
          human_category: humanCategory.trim() || undefined,
          notes: humanNotes.trim() || undefined,
        };
      });

      await submitCalibrationReview({
        interaction_id: latest.interaction_id,
        evaluator_version: latest.evaluator_version,
        metric_reviews: reviews,
        overall_human_decision: humanDecision,
      });
      setReviewFeedback('Human calibration review saved.');
      onCalibrationSubmitted();
    } catch (err) {
      setReviewFeedback(err instanceof Error ? err.message : 'Failed to submit review.');
    } finally {
      setSubmittingReview(false);
    }
  };

  return (
    <aside className="w-full lg:w-[520px] xl:w-[580px] shrink-0 lg:sticky lg:top-4 bg-white/90 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_8px_30px_-10px_rgba(15,23,42,0.1)] flex flex-col max-h-[calc(100vh-3rem)] overflow-hidden">
      {/* Header */}
      <div className="px-4 py-3 border-b border-slate-200 flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex items-center gap-2 flex-wrap">
            <h3 className="text-sm font-semibold text-slate-900 truncate">
              {latest ? latest.interaction_id : 'Call Evaluation'}
            </h3>
            {latest && <DecisionBadge decision={latest.decision} />}
          </div>
          {latest && (
            <p className="text-xs text-slate-500 mt-0.5">
              {latest.campaign_name || latest.campaign_id || 'No Campaign'}
            </p>
          )}
        </div>
        <div className="flex items-center gap-1.5 shrink-0">
          {latest && onAddReview && (
            <button
              type="button"
              onClick={() => onAddReview(latest)}
              className="px-2.5 py-1.5 text-xs font-medium rounded-md bg-[#2563EB] hover:bg-blue-700 text-white inline-flex items-center gap-1.5 shadow-sm"
            >
              {isReviewed ? 'Edit Review' : 'Add Review'}
            </button>
          )}
          {latest && (
            <button
              type="button"
              disabled={reEvaluating}
              onClick={() => onReEvaluate(latest)}
              className="px-2.5 py-1.5 text-xs font-medium rounded-md border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${reEvaluating ? 'animate-spin' : ''}`} />
              {reEvaluating ? 'Queuing...' : 'Re-evaluate'}
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close detail panel"
            className="p-1.5 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>
      </div>

      {loading && (
        <div className="p-8 text-center text-sm text-slate-500">Loading evaluation details...</div>
      )}

      {error && !loading && (
        <div className="m-4 p-3 rounded-md bg-red-50 border border-red-200 text-xs text-red-700">
          {error}
        </div>
      )}

      {latest && !loading && (
        <>
          {/* Version comparison banner if multiple versions exist */}
          {previous && (
            <div className="px-4 py-2 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-xs">
              <span className="text-slate-600">
                {detail.versions.length} evaluation versions recorded
              </span>
              <button
                type="button"
                onClick={() => setShowCompare((v) => !v)}
                className="text-[#2563EB] hover:underline font-medium inline-flex items-center gap-1"
              >
                <GitCompare className="w-3.5 h-3.5" />
                {showCompare ? 'Hide Comparison' : 'Compare with Previous'}
              </button>
            </div>
          )}

          {showCompare && previous && (
            <div className="px-4 py-3 bg-slate-50/70 border-b border-slate-200 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <div>
                  <span className="text-slate-500">Previous ({previous.profile_version}): </span>
                  <DecisionBadge decision={previous.decision} />{' '}
                  <span className="font-semibold ml-1">{formatScore(previous.overall_score)}</span>
                </div>
                <ArrowRight className="w-3.5 h-3.5 text-slate-400" />
                <div>
                  <span className="text-slate-500">Latest ({latest.profile_version}): </span>
                  <DecisionBadge decision={latest.decision} />{' '}
                  <span className="font-semibold ml-1">{formatScore(latest.overall_score)}</span>
                </div>
              </div>
              <div className="grid grid-cols-1 gap-1 pt-1">
                {latest.metric_results.map((m) => {
                  const prevM = previous.metric_results.find((pm) => pm.metric_name === m.metric_name);
                  const delta =
                    m.score !== null && prevM?.score !== null && prevM?.score !== undefined
                      ? Math.round((m.score - prevM.score) * 100)
                      : null;
                  return (
                    <div key={m.metric_name} className="flex items-center justify-between text-[11px]">
                      <span className="text-slate-600">{formatMetricName(m.metric_name)}</span>
                      <span className="font-mono text-slate-800">
                        {formatScore(prevM?.score)} → {formatScore(m.score)}
                        {delta !== null && delta !== 0 && (
                          <span className={delta > 0 ? 'text-emerald-600 ml-1' : 'text-red-600 ml-1'}>
                            ({delta > 0 ? `+${delta}%` : `${delta}%`})
                          </span>
                        )}
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Call Recording Player (always accessible across report & transcript) */}
          <RecordingPlayer
            signedUrl={detail?.signed_recording_url}
            interactionId={latest?.interaction_id}
            appId={latest?.agent_id}
            fallbackDurationSeconds={detail?.duration_seconds}
          />

          {/* Tabs */}
          <div className="px-4 border-b border-slate-200 flex items-center gap-5 bg-white">
            {(
              [
                ['evaluation', 'Evaluation'],
                ['transcript', 'Transcript'],
                ['call_details', 'Call Details'],
                ['human_review', 'Human Review'],
              ] as Array<[DetailTab, string]>
            ).map(([key, label]) => (
              <button
                key={key}
                type="button"
                onClick={() => setActiveTab(key)}
                className={`py-2.5 text-xs font-medium border-b-2 transition-colors ${
                  activeTab === key
                    ? 'border-[#2563EB] text-[#2563EB]'
                    : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Body */}
          <div className="p-4 overflow-y-auto space-y-5 flex-1">
            {activeTab === 'evaluation' && (
              <>
                {/* Top Summary Strip */}
                <div className="grid grid-cols-3 gap-3 p-3 rounded-lg border border-slate-200 bg-slate-50/50 text-xs">
                  <div>
                    <div className="text-slate-500">Overall Score</div>
                    <div className="text-base font-semibold text-slate-900 mt-0.5">
                      {formatScore(latest.overall_score)}
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-500">Confidence</div>
                    <div className="text-base font-semibold text-slate-900 mt-0.5">
                      {Math.round(latest.confidence * 100)}%
                    </div>
                  </div>
                  <div>
                    <div className="text-slate-500">Deterministic</div>
                    <div className="text-base font-semibold text-slate-900 mt-0.5">
                      {latest.deterministic_passed ? 'Passed' : 'Failed'}
                    </div>
                  </div>
                </div>

                {/* Failure Findings & Root Cause */}
                {latest.findings.length > 0 && (
                  <section className="space-y-2.5">
                    <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                      Failure Findings & Root Cause ({latest.findings.length})
                    </h4>
                    {latest.findings.map((f) => (
                      <div
                        key={f.finding_id}
                        className="rounded-lg border border-slate-200 bg-white p-3 space-y-2 text-xs"
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <SeverityBadge severity={f.severity} />
                            <span className="font-semibold text-slate-900">
                              {f.failure_subcategory.replace(/_/g, ' ')}
                            </span>
                            <span className="text-slate-400">·</span>
                            <span className="text-slate-500">{f.failure_category}</span>
                          </div>
                          <span className="text-[11px] text-slate-500 shrink-0">
                            Attr: <strong className="text-slate-700">{f.attribution}</strong> (
                            {Math.round(f.confidence * 100)}%)
                          </span>
                        </div>

                        <p className="text-slate-700">{f.description}</p>

                        <div className="grid grid-cols-1 gap-1.5 bg-slate-50 rounded p-2 border border-slate-100">
                          <div>
                            <span className="font-medium text-slate-600">Expected: </span>
                            <span className="text-slate-700">{f.expected_behavior}</span>
                          </div>
                          <div>
                            <span className="font-medium text-slate-600">Actual: </span>
                            <span className="text-slate-700">{f.actual_behavior}</span>
                          </div>
                          <div>
                            <span className="font-medium text-slate-600">Root Cause: </span>
                            <span className="text-slate-700">{f.root_cause}</span>
                          </div>
                          <div>
                            <span className="font-medium text-[#2563EB]">Recommended Action: </span>
                            <span className="text-slate-800">{f.recommended_action}</span>
                          </div>
                        </div>

                        {f.transcript_evidence.length > 0 && (
                          <div className="flex items-center justify-between gap-2 pt-1">
                            <p className="text-[11px] text-slate-500 truncate italic">
                              “{f.transcript_evidence[0]}”
                            </p>
                            {f.turn_reference && (
                              <button
                                type="button"
                                onClick={() => handleJumpToTurn(f)}
                                className="text-[11px] font-medium text-[#2563EB] hover:underline shrink-0"
                              >
                                View {f.turn_reference} →
                              </button>
                            )}
                          </div>
                        )}
                      </div>
                    ))}
                  </section>
                )}

                {/* 5 DeepEval Metric Results */}
                <section className="space-y-2.5">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    DeepEval Metric Results
                  </h4>
                  <div className="space-y-2.5">
                    {latest.metric_results.map((m) => (
                      <div
                        key={m.metric_name}
                        className="rounded-lg border border-slate-200 p-3 space-y-2 bg-white"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="text-xs font-semibold text-slate-900">
                              {formatMetricName(m.metric_name)}
                            </span>
                            <span
                              className={`text-[11px] font-medium px-1.5 py-0.5 rounded ${
                                m.status === 'PASS'
                                  ? 'bg-emerald-50 text-emerald-700'
                                  : m.status === 'FAIL'
                                  ? 'bg-red-50 text-red-700'
                                  : 'bg-slate-100 text-slate-600'
                              }`}
                            >
                              {m.status}
                            </span>
                          </div>
                          <div className="text-xs text-slate-600 font-mono">
                            {formatScore(m.score)} / {formatScore(m.threshold)} · conf{' '}
                            {Math.round(m.confidence * 100)}%
                          </div>
                        </div>
                        <ScoreBar
                          score={m.score}
                          threshold={m.threshold}
                          inconclusive={m.inconclusive}
                        />
                        {m.reason && <p className="text-xs text-slate-600 leading-relaxed">{m.reason}</p>}
                      </div>
                    ))}
                  </div>
                </section>

                {/* 8 Deterministic Checks (separate from DeepEval) */}
                <section className="space-y-2">
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Deterministic Validation Checks
                  </h4>
                  <div className="border border-slate-200 rounded-lg divide-y divide-slate-100">
                    {latest.deterministic_checks.map((c) => (
                      <div
                        key={c.check_name}
                        className="px-3 py-2 flex items-start justify-between gap-3 text-xs"
                      >
                        <div className="flex items-start gap-2 min-w-0">
                          {c.passed ? (
                            <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600 shrink-0 mt-0.5" />
                          ) : c.severity === 'critical' ? (
                            <XCircle className="w-3.5 h-3.5 text-red-600 shrink-0 mt-0.5" />
                          ) : (
                            <AlertCircle className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                          )}
                          <div>
                            <div className="font-medium text-slate-800">
                              {c.check_name.replace(/_/g, ' ')}
                            </div>
                            <div className="text-slate-500">{c.message}</div>
                          </div>
                        </div>
                        <span
                          className={`text-[11px] font-medium shrink-0 ${
                            c.passed ? 'text-emerald-700' : 'text-red-700'
                          }`}
                        >
                          {c.passed ? 'PASS' : 'FAIL'}
                        </span>
                      </div>
                    ))}
                  </div>
                </section>
              </>
            )}

            {activeTab === 'transcript' && (
              <TranscriptViewer
                turns={detail?.transcript || []}
                findings={latest.findings}
                highlightedTurn={highlightedTurn}
              />
            )}

            {activeTab === 'call_details' && (
              <div className="space-y-4 text-xs">
                <dl className="grid grid-cols-2 gap-3 p-3 rounded-lg border border-slate-200 bg-slate-50/50">
                  <div>
                    <dt className="text-slate-500">Interaction ID</dt>
                    <dd className="font-mono text-slate-900 mt-0.5 break-all">
                      {latest.interaction_id}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Campaign</dt>
                    <dd className="text-slate-900 mt-0.5">
                      {latest.campaign_name || latest.campaign_id || '—'}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Duration</dt>
                    <dd className="text-slate-900 mt-0.5">{formatDuration(detail?.duration_seconds)}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Evaluator Version</dt>
                    <dd className="text-slate-900 mt-0.5">{latest.evaluator_version}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Profile Version</dt>
                    <dd className="text-slate-900 mt-0.5">
                      {latest.profile_name} v{latest.profile_version}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Judge Model</dt>
                    <dd className="text-slate-900 mt-0.5">{latest.judge_model}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Last Evaluated</dt>
                    <dd className="text-slate-900 mt-0.5">{formatDateTime(latest.evaluated_at)}</dd>
                  </div>
                </dl>

                {detail?.call_summary && (
                  <div className="p-3 rounded-lg border border-slate-200 bg-white space-y-1">
                    <div className="font-semibold text-slate-700">Sanitized Call Summary</div>
                    <p className="text-slate-600 leading-relaxed">{detail.call_summary}</p>
                  </div>
                )}

                {latest.early_disconnect && (
                  <div className="p-3 rounded-lg border border-amber-200 bg-amber-50/50 text-amber-800 flex items-center gap-2">
                    <ShieldAlert className="w-4 h-4 shrink-0" />
                    <span>Early disconnection detected on this call.</span>
                  </div>
                )}
              </div>
            )}

            {activeTab === 'human_review' && (
              <form onSubmit={handleSubmitReview} className="space-y-4 text-xs">
                <div>
                  <label className="block font-medium text-slate-700 mb-1">
                    Human Overall Decision
                  </label>
                  <select
                    value={humanDecision}
                    onChange={(e) => setHumanDecision(e.target.value as EvaluationDecision)}
                    className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs bg-white"
                  >
                    <option value="PASS">PASS</option>
                    <option value="FAIL">FAIL</option>
                    <option value="INCONCLUSIVE">INCONCLUSIVE</option>
                    <option value="REVIEW_REQUIRED">REVIEW_REQUIRED</option>
                  </select>
                </div>

                <div className="space-y-2">
                  <div className="font-medium text-slate-700">Per-Metric Agreement</div>
                  {latest.metric_results.map((m) => (
                    <div
                      key={m.metric_name}
                      className="flex items-center justify-between gap-2 p-2 rounded border border-slate-200"
                    >
                      <div>
                        <span className="font-medium text-slate-800">
                          {formatMetricName(m.metric_name)}
                        </span>
                        <span className="text-slate-400 ml-1.5">
                          ({m.status}, {formatScore(m.score)})
                        </span>
                      </div>
                      <select
                        value={metricVerdicts[m.metric_name] || 'correct'}
                        onChange={(e) =>
                          setMetricVerdicts((prev) => ({
                            ...prev,
                            [m.metric_name]: e.target.value as HumanVerdict,
                          }))
                        }
                        className="rounded border border-slate-200 px-2 py-1 text-xs bg-white"
                      >
                        <option value="correct">Agree (Correct)</option>
                        <option value="incorrect">Disagree (Incorrect)</option>
                        <option value="inconclusive">Inconclusive</option>
                      </select>
                    </div>
                  ))}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">
                      Failure Category (optional)
                    </label>
                    <input
                      type="text"
                      value={humanCategory}
                      onChange={(e) => setHumanCategory(e.target.value)}
                      placeholder="e.g. guardrail_violation"
                      className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs"
                    />
                  </div>
                  <div>
                    <label className="block font-medium text-slate-700 mb-1">Severity</label>
                    <select
                      value={humanSeverity}
                      onChange={(e) => setHumanSeverity(e.target.value as Severity)}
                      className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs bg-white"
                    >
                      <option value="critical">Critical</option>
                      <option value="high">High</option>
                      <option value="medium">Medium</option>
                      <option value="low">Low</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block font-medium text-slate-700 mb-1">Reviewer Notes</label>
                  <textarea
                    rows={3}
                    value={humanNotes}
                    onChange={(e) => setHumanNotes(e.target.value)}
                    placeholder="Document evidence or calibration observations..."
                    className="w-full rounded-md border border-slate-200 px-2.5 py-1.5 text-xs"
                  />
                </div>

                {reviewFeedback && (
                  <div className="p-2 rounded bg-slate-50 border border-slate-200 text-slate-700">
                    {reviewFeedback}
                  </div>
                )}

                <button
                  type="submit"
                  disabled={submittingReview}
                  className="w-full py-2 px-3 rounded-md bg-[#2563EB] hover:bg-blue-700 text-white font-medium text-xs disabled:opacity-50"
                >
                  {submittingReview ? 'Saving Review...' : 'Submit Calibration Review'}
                </button>
              </form>
            )}
          </div>
        </>
      )}
    </aside>
  );
}
