'use client';

import React, { useEffect, useMemo, useState } from 'react';
import { ArrowUpRight, CheckCircle2, Loader2, ShieldAlert, X } from 'lucide-react';
import {
  fetchInteractionEvaluationDetail,
  submitCalibrationReview,
  type CalibrationRecord,
  type CalibrationReport,
  type EvaluationDecision,
  type HumanMetricReviewInput,
  type HumanVerdict,
  type InteractionEvaluationDetailResponse,
  type InteractionEvaluationResult,
  type Severity,
} from '@/lib/voice/evaluations-api';
import {
  DecisionBadge,
  formatDateTime,
  formatMetricName,
  formatScore,
} from './eval-ui-helpers';
import { RecordingPlayer } from './RecordingPlayer';
import { TranscriptViewer } from './TranscriptViewer';

interface CalibrationTabProps {
  report: CalibrationReport | null;
  calibrations: CalibrationRecord[];
  autoDecisions?: Record<string, { decision: EvaluationDecision; overall_score?: number | null }>;
  results: InteractionEvaluationResult[];
  loading: boolean;
  error: string | null;
  reviewTarget: InteractionEvaluationResult | null;
  onClearReviewTarget: () => void;
  onReviewSubmitted: () => void;
  onInspectInteraction: (interactionId: string) => void;
}

function shortInteractionId(id: string): string {
  return id.includes('/') ? id.split('/').pop() || id : id;
}

export function CalibrationTab({
  report,
  calibrations,
  autoDecisions,
  results,
  loading,
  error,
  reviewTarget,
  onClearReviewTarget,
  onReviewSubmitted,
  onInspectInteraction,
}: CalibrationTabProps) {
  const [onlyDisagreements, setOnlyDisagreements] = useState(false);

  // Inline human review form state when reviewTarget is active
  const [humanDecision, setHumanDecision] = useState<EvaluationDecision>('PASS');
  const [metricVerdicts, setMetricVerdicts] = useState<Record<string, HumanVerdict>>({});
  const [humanSeverity, setHumanSeverity] = useState<Severity>('medium');
  const [humanNotes, setHumanNotes] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [reviewDetail, setReviewDetail] = useState<InteractionEvaluationDetailResponse | null>(null);
  const [reviewDetailLoading, setReviewDetailLoading] = useState(false);

  useEffect(() => {
    if (!reviewTarget) {
      setReviewDetail(null);
      return;
    }
    const existing = calibrations.find((c) => c.interaction_id === reviewTarget.interaction_id);
    setHumanDecision(existing?.overall_human_decision || reviewTarget.decision);
    const initialVerdicts: Record<string, HumanVerdict> = {};
    for (const m of reviewTarget.metric_results || []) {
      const prev = existing?.metric_reviews?.find((r) => r.metric_name === m.metric_name);
      initialVerdicts[m.metric_name] = prev?.human_verdict || 'correct';
    }
    setMetricVerdicts(initialVerdicts);
    setHumanNotes(
      existing?.metric_reviews?.find((m) => m.notes && m.notes.trim())?.notes || ''
    );
    setSubmitError(null);

    let active = true;
    setReviewDetailLoading(true);
    fetchInteractionEvaluationDetail(reviewTarget.interaction_id, reviewTarget.agent_id)
      .then((res) => {
        if (active) setReviewDetail(res);
      })
      .catch(() => {
        if (active) setReviewDetail(null);
      })
      .finally(() => {
        if (active) setReviewDetailLoading(false);
      });

    return () => {
      active = false;
    };
  }, [reviewTarget, calibrations]);

  const handleSubmitReview = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!reviewTarget) return;
    setSubmitting(true);
    setSubmitError(null);
    try {
      const metricReviews: HumanMetricReviewInput[] = (reviewTarget.metric_results || []).map(
        (m) => {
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
            notes: humanNotes.trim() || undefined,
          };
        }
      );

      await submitCalibrationReview({
        interaction_id: reviewTarget.interaction_id,
        evaluator_version: reviewTarget.evaluator_version,
        metric_reviews: metricReviews,
        overall_human_decision: humanDecision,
      });

      onReviewSubmitted();
      onClearReviewTarget();
    } catch (err) {
      setSubmitError(err instanceof Error ? err.message : 'Failed to submit calibration review.');
    } finally {
      setSubmitting(false);
    }
  };

  const resultByInteraction = useMemo(() => {
    const map = new Map<string, InteractionEvaluationResult>();
    for (const r of results) {
      map.set(r.interaction_id, r);
    }
    return map;
  }, [results]);

  const enrichedCalibrations = useMemo(() => {
    return calibrations.map((c) => {
      const autoResult = resultByInteraction.get(c.interaction_id);
      const autoMeta = autoDecisions?.[c.interaction_id];
      const autoDecision = autoMeta?.decision || autoResult?.decision || null;
      const autoScore = autoMeta?.overall_score ?? autoResult?.overall_score ?? null;
      const finalVerdict = c.overall_human_decision || autoDecision || null;
      const isOverride = Boolean(
        autoDecision && c.overall_human_decision && autoDecision !== c.overall_human_decision
      );
      const incorrectMetrics = (c.metric_reviews || []).filter(
        (m) => m.human_verdict === 'incorrect'
      );
      const decisionMismatch =
        Boolean(autoDecision && c.overall_human_decision) &&
        autoDecision !== c.overall_human_decision;
      const hasDisagreement = decisionMismatch || incorrectMetrics.length > 0;
      const firstNote =
        (c.metric_reviews || []).find((m) => m.notes && m.notes.trim())?.notes || null;

      return {
        record: c,
        autoDecision,
        autoScore,
        finalVerdict,
        isOverride,
        incorrectMetrics,
        hasDisagreement,
        firstNote,
      };
    });
  }, [calibrations, autoDecisions, resultByInteraction]);

  const visibleCalibrations = useMemo(() => {
    if (!onlyDisagreements) return enrichedCalibrations;
    return enrichedCalibrations.filter((item) => item.hasDisagreement);
  }, [enrichedCalibrations, onlyDisagreements]);

  if (loading) {
    return (
      <div className="bg-white border border-slate-200 rounded-xl p-8 text-center text-sm text-slate-500">
        Loading human calibration data...
      </div>
    );
  }

  if (error) {
    return (
      <div className="bg-red-50 border border-red-200 rounded-xl p-4 text-xs text-red-700">
        {error}
      </div>
    );
  }

  const metricStatsEntries = Object.entries(report?.per_metric_stats || {});
  const overScoringSet = new Set(report?.over_scoring_metrics || []);
  const underScoringSet = new Set(report?.under_scoring_metrics || []);

  return (
    <div className="space-y-6">
      {/* Inline Human Calibration Review Form (when triggered via "Add Review") */}
      {reviewTarget && (
        <form
          onSubmit={handleSubmitReview}
          className="bg-white border-2 border-[#2563EB]/30 rounded-xl p-5 space-y-4 shadow-sm"
        >
          <div className="flex items-start justify-between gap-3 border-b border-slate-200 pb-3">
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-sm font-semibold text-slate-900">
                  Human Calibration Review
                </h3>
                <span className="font-mono text-xs text-slate-600">
                  {shortInteractionId(reviewTarget.interaction_id)}
                </span>
                <DecisionBadge decision={reviewTarget.decision} />
                <span className="text-xs text-slate-500">
                  Auto Score: {formatScore(reviewTarget.overall_score)}
                </span>
              </div>
              <p className="text-xs text-slate-500 mt-0.5">
                {reviewTarget.campaign_name || reviewTarget.campaign_id || 'No Campaign'}
              </p>
            </div>
            <button
              type="button"
              onClick={onClearReviewTarget}
              aria-label="Cancel review"
              className="p-1 rounded-md text-slate-400 hover:text-slate-700 hover:bg-slate-100"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          {/* Recording, Transcript & Output Variables + Automated Rationale & Review Form */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 items-start">
            {/* Left: Recording, Output Variables, Call Summary & Transcript */}
            <div className="lg:col-span-6 border border-slate-200 rounded-xl overflow-hidden bg-white">
              <RecordingPlayer
                signedUrl={reviewDetail?.signed_recording_url}
                interactionId={reviewTarget.interaction_id}
                appId={reviewTarget.agent_id}
                fallbackDurationSeconds={reviewDetail?.duration_seconds}
              />

              {reviewDetailLoading ? (
                <div className="p-8 text-center text-xs text-slate-500 inline-flex items-center justify-center gap-2 w-full">
                  <Loader2 className="w-4 h-4 animate-spin text-[#2563EB]" />
                  Loading recording details, transcript, and output variables...
                </div>
              ) : (
                <div className="p-4 space-y-5">
                  {/* Output Variables (short fields in compact grid, long fields full-width) */}
                  {(() => {
                    const rawVars = reviewDetail?.extracted_variables || {};
                    const entries = Object.entries(rawVars).filter(
                      ([k]) => k !== 'call_summary'
                    );
                    const summaryText =
                      reviewDetail?.call_summary ||
                      (typeof rawVars.call_summary === 'string' ? rawVars.call_summary : null);

                    return (
                      <>
                        <div className="space-y-2">
                          <div className="flex items-center justify-between">
                            <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                              Output Variables
                            </span>
                            <span className="text-[11px] text-slate-400">
                              {entries.length} {entries.length === 1 ? 'field' : 'fields'}
                            </span>
                          </div>
                          {entries.length > 0 ? (
                            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                              {entries.map(([k, v]) => {
                                const displayVal =
                                  v === null || v === undefined || v === ''
                                    ? '—'
                                    : typeof v === 'object'
                                    ? JSON.stringify(v)
                                    : String(v);
                                const isLong = displayVal.length > 60;
                                return (
                                  <div
                                    key={k}
                                    className={`px-3 py-2 rounded-lg border border-slate-200 bg-slate-50/70 text-xs ${
                                      isLong ? 'sm:col-span-2' : ''
                                    }`}
                                  >
                                    <div className="text-[11px] text-slate-500 font-mono truncate">
                                      {k}
                                    </div>
                                    <div className="text-slate-900 font-medium break-words mt-0.5 leading-snug">
                                      {displayVal}
                                    </div>
                                  </div>
                                );
                              })}
                            </div>
                          ) : (
                            <div className="text-xs text-slate-400">
                              No output variables extracted for this call.
                            </div>
                          )}
                        </div>

                        {summaryText && (
                          <div className="space-y-1.5">
                            <div className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                              Call Summary
                            </div>
                            <p className="text-xs text-slate-700 bg-slate-50/70 border border-slate-200 rounded-lg p-3 leading-relaxed">
                              {summaryText}
                            </p>
                          </div>
                        )}
                      </>
                    );
                  })()}

                  {/* Transcript */}
                  <div className="space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
                        Transcript
                      </span>
                      <span className="text-[11px] text-slate-400">
                        {(reviewDetail?.transcript || []).length} turns
                      </span>
                    </div>
                    <div className="max-h-80 overflow-y-auto pr-1 border border-slate-200 rounded-lg p-2.5 bg-slate-50/30">
                      <TranscriptViewer
                        turns={reviewDetail?.transcript || []}
                        findings={reviewTarget.findings || []}
                      />
                    </div>
                  </div>
                </div>
              )}
            </div>

            {/* Right: Why Automated Evaluator Flagged It + Human Review Form */}
            <div className="lg:col-span-6 space-y-5">
              {/* Automated Evaluation Rationale (Why Gemini / DeepEval marked FAIL or PASS) */}
              {(() => {
                const failedMetrics = (reviewTarget.metric_results || []).filter(
                  (m) => m.passed === false || m.status === 'FAIL'
                );
                const hasFindings = (reviewTarget.findings || []).length > 0;
                const isFailure =
                  reviewTarget.decision === 'FAIL' ||
                  reviewTarget.decision === 'REVIEW_REQUIRED' ||
                  hasFindings ||
                  failedMetrics.length > 0;

                return (
                  <div
                    className={`rounded-xl border p-4 space-y-3 ${
                      isFailure
                        ? 'border-red-200 bg-red-50/40'
                        : 'border-slate-200 bg-slate-50/60'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <ShieldAlert
                          className={`w-4 h-4 shrink-0 ${
                            isFailure ? 'text-red-600' : 'text-slate-500'
                          }`}
                        />
                        <span className="text-xs font-semibold text-slate-900">
                          {isFailure
                            ? 'Why Automated Evaluator Flagged This Call'
                            : 'Automated Evaluation Summary'}
                        </span>
                      </div>
                      <DecisionBadge decision={reviewTarget.decision} />
                    </div>

                    {hasFindings && (
                      <div className="space-y-2">
                        {reviewTarget.findings.map((f) => (
                          <div
                            key={f.finding_id}
                            className="rounded-lg border border-red-200/80 bg-white p-3 text-xs space-y-1.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-semibold text-slate-900 capitalize">
                                {f.failure_subcategory.replace(/_/g, ' ')}
                              </span>
                              <span className="text-[11px] uppercase font-semibold px-1.5 py-0.5 rounded bg-red-50 text-red-700 border border-red-200">
                                {f.severity}
                              </span>
                            </div>
                            <p className="text-slate-700 leading-relaxed">{f.description}</p>
                            {f.root_cause && (
                              <p className="text-[11px] text-slate-500">
                                <span className="font-medium text-slate-700">Root cause: </span>
                                {f.root_cause}
                              </p>
                            )}
                            {f.transcript_evidence?.[0] && (
                              <p className="text-[11px] text-slate-500 italic bg-slate-50 rounded px-2 py-1 border border-slate-100">
                                “{f.transcript_evidence[0]}”
                              </p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {failedMetrics.length > 0 && (
                      <div className="space-y-2">
                        {failedMetrics.map((m) => (
                          <div
                            key={m.metric_name}
                            className="rounded-lg border border-red-200/80 bg-white p-3 text-xs space-y-1"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-semibold text-slate-900">
                                {formatMetricName(m.metric_name)}
                              </span>
                              <span className="font-mono text-[11px] font-semibold text-red-700">
                                {formatScore(m.score)} / {formatScore(m.threshold)}
                              </span>
                            </div>
                            {m.reason && (
                              <p className="text-slate-700 leading-relaxed">{m.reason}</p>
                            )}
                          </div>
                        ))}
                      </div>
                    )}

                    {!hasFindings && failedMetrics.length === 0 && (
                      <p className="text-xs text-slate-600">
                        All automated metrics passed their thresholds for this call.
                      </p>
                    )}
                  </div>
                );
              })()}

              {/* Human Pass / Fail Decision */}
          <div className="space-y-1.5">
            <label className="block text-xs font-medium text-slate-700">
              Final Verdict
            </label>
            <div className="flex flex-wrap items-center gap-2">
              {(
                [
                  { value: 'PASS', label: 'Pass', active: 'bg-emerald-600 text-white border-emerald-600' },
                  { value: 'FAIL', label: 'Fail', active: 'bg-red-600 text-white border-red-600' },
                  {
                    value: 'REVIEW_REQUIRED',
                    label: 'Review Required',
                    active: 'bg-amber-600 text-white border-amber-600',
                  },
                  {
                    value: 'INCONCLUSIVE',
                    label: 'Inconclusive',
                    active: 'bg-slate-700 text-white border-slate-700',
                  },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setHumanDecision(opt.value)}
                  className={`px-3 py-1.5 rounded-lg border text-xs font-medium transition-colors ${
                    humanDecision === opt.value
                      ? opt.active
                      : 'bg-white text-slate-700 border-slate-200 hover:bg-slate-50'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Per-Metric Agreement (Single-column, aligned with Gemini reason) */}
          <div className="space-y-2">
            <div className="text-xs font-medium text-slate-700">Per-Metric Agreement</div>
            <div className="space-y-2">
              {(reviewTarget.metric_results || []).map((m) => {
                const isMetricFail = m.passed === false || m.status === 'FAIL';
                return (
                  <div
                    key={m.metric_name}
                    className="flex items-start justify-between gap-3 p-3 rounded-lg border border-slate-200 bg-white text-xs"
                  >
                    <div className="min-w-0 space-y-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <span className="font-semibold text-slate-900">
                          {formatMetricName(m.metric_name)}
                        </span>
                        <span
                          className={`inline-flex items-center px-1.5 py-0.5 rounded text-[10px] font-semibold border ${
                            isMetricFail
                              ? 'bg-red-50 text-red-700 border-red-200'
                              : 'bg-emerald-50 text-emerald-700 border-emerald-200'
                          }`}
                        >
                          {m.status} · {formatScore(m.score)}
                        </span>
                      </div>
                      {m.reason && (
                        <p className="text-[11px] text-slate-500 leading-relaxed line-clamp-2">
                          {m.reason}
                        </p>
                      )}
                    </div>
                    <select
                      value={metricVerdicts[m.metric_name] || 'correct'}
                      onChange={(e) =>
                        setMetricVerdicts((prev) => ({
                          ...prev,
                          [m.metric_name]: e.target.value as HumanVerdict,
                        }))
                      }
                      className="shrink-0 w-36 rounded-md border border-slate-200 px-2.5 py-1.5 text-xs bg-white text-slate-700 focus:outline-none focus:border-[#2563EB]"
                    >
                      <option value="correct">Agree (Correct)</option>
                      <option value="incorrect">Disagree (Incorrect)</option>
                      <option value="inconclusive">Inconclusive</option>
                    </select>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-4 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Severity</label>
              <select
                value={humanSeverity}
                onChange={(e) => setHumanSeverity(e.target.value as Severity)}
                className="w-full rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs bg-white text-slate-700"
              >
                <option value="critical">Critical</option>
                <option value="high">High</option>
                <option value="medium">Medium</option>
                <option value="low">Low</option>
              </select>
            </div>
            <div className="sm:col-span-3">
              <label className="block text-xs font-medium text-slate-700 mb-1">
                Reviewer Notes (optional)
              </label>
              <input
                type="text"
                value={humanNotes}
                onChange={(e) => setHumanNotes(e.target.value)}
                placeholder="Explain why you agree or disagree with the automated score..."
                className="w-full rounded-lg border border-slate-200 px-3 py-1.5 text-xs text-slate-700"
              />
            </div>
          </div>

          {submitError && (
            <div className="p-2.5 rounded-lg bg-red-50 border border-red-200 text-xs text-red-700">
              {submitError}
            </div>
          )}

          <div className="flex items-center justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClearReviewTarget}
              className="px-3 py-1.5 rounded-lg border border-slate-200 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="px-4 py-1.5 rounded-lg bg-[#2563EB] hover:bg-blue-700 text-white text-xs font-medium inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              <CheckCircle2 className="w-3.5 h-3.5" />
              {submitting ? 'Saving Review...' : 'Verify & Save Review'}
            </button>
          </div>
            </div>
          </div>
        </form>
      )}

      {/* 4 Calibration KPIs */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">Reviewed Calls</div>
          <div className="text-2xl font-bold text-[#0F172A] mt-1.5 tabular-nums">
            {report?.total_reviewed_calls ?? 0}
          </div>
          <div className="text-xs text-[#64748B] mt-1.5">
            {report?.total_reviewed_metrics ?? 0} metric verdicts
          </div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">Reviewer / Auto Agreement</div>
          <div className="text-2xl font-bold text-[#0F172A] mt-1.5 tabular-nums">
            {report?.agreement_rate ?? 0}%
          </div>
          <div className="text-xs text-[#64748B] mt-1.5">Across reviewed verdicts</div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">False Positive Rate</div>
          <div className="text-2xl font-bold text-amber-600 mt-1.5 tabular-nums">
            {report?.false_positive_rate ?? 0}%
          </div>
          <div className="text-xs text-[#64748B] mt-1.5">Auto flagged fail, human passed</div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] p-5">
          <div className="text-xs font-medium text-[#64748B]">False Negative Rate</div>
          <div className="text-2xl font-bold text-red-600 mt-1.5 tabular-nums">
            {report?.false_negative_rate ?? 0}%
          </div>
          <div className="text-xs text-[#64748B] mt-1.5">Auto passed, human flagged fail</div>
        </div>
      </div>

      {/* Per-Metric Evaluator Accuracy & Bias */}
      <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold text-slate-900">
              Metric Agreement &amp; Scoring Bias
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Audit where automated metrics agree with or drift from human reviewers
            </p>
          </div>
          {report?.evaluator_version && (
            <span className="text-xs text-slate-400 font-mono">
              Evaluator v{report.evaluator_version}
            </span>
          )}
        </div>

        {metricStatsEntries.length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-500">
            No per-metric calibration stats yet. Click &ldquo;Add Review&rdquo; on any call in Call Evaluations to measure metric drift.
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/70 text-slate-500">
                  <th className="py-2.5 px-4 font-medium">Metric</th>
                  <th className="py-2.5 px-4 font-medium text-right">Reviewed</th>
                  <th className="py-2.5 px-4 font-medium text-right">Agreements</th>
                  <th className="py-2.5 px-4 font-medium text-right">False Positives</th>
                  <th className="py-2.5 px-4 font-medium text-right">False Negatives</th>
                  <th className="py-2.5 px-4 font-medium text-right">Agreement Rate</th>
                  <th className="py-2.5 px-4 font-medium text-right">Signal</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {metricStatsEntries.map(([metricName, stats]) => {
                  const isOver = overScoringSet.has(metricName);
                  const isUnder = underScoringSet.has(metricName);
                  return (
                    <tr key={metricName} className="hover:bg-slate-50/60">
                      <td className="py-3 px-4 font-medium text-slate-900">
                        {formatMetricName(metricName)}
                      </td>
                      <td className="py-3 px-4 text-right tabular-nums text-slate-700">
                        {stats.reviewed}
                      </td>
                      <td className="py-3 px-4 text-right tabular-nums text-slate-700">
                        {stats.agreements}
                      </td>
                      <td className="py-3 px-4 text-right tabular-nums text-amber-700">
                        {stats.false_positives}
                      </td>
                      <td className="py-3 px-4 text-right tabular-nums text-red-700">
                        {stats.false_negatives}
                      </td>
                      <td className="py-3 px-4 text-right tabular-nums font-semibold text-slate-900">
                        {stats.agreement_rate}%
                      </td>
                      <td className="py-3 px-4 text-right">
                        {isOver ? (
                          <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium bg-amber-50 text-amber-700 border border-amber-200">
                            Over-scoring
                          </span>
                        ) : isUnder ? (
                          <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium bg-red-50 text-red-700 border border-red-200">
                            Under-scoring
                          </span>
                        ) : (
                          <span className="inline-flex items-center px-2 py-0.5 rounded text-[11px] font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                            Calibrated
                          </span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

        {report && report.recommendations.length > 0 && (
          <div className="px-5 py-3.5 bg-slate-50/70 border-t border-slate-200 text-xs space-y-1">
            <div className="font-semibold text-slate-800">Calibration Recommendations</div>
            <ul className="list-disc pl-4 text-slate-600 space-y-0.5">
              {report.recommendations.map((rec, i) => (
                <li key={i}>{rec}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {/* Completed Human Reviews & Disagreements Log */}
      <div className="space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <h3 className="text-base font-semibold text-slate-900">
              Completed Reviews &amp; Disagreements
            </h3>
            <p className="text-xs text-slate-500 mt-0.5">
              Audit log of submitted final verdicts compared against previous agent output
            </p>
          </div>

          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
            <button
              type="button"
              onClick={() => setOnlyDisagreements(false)}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                !onlyDisagreements
                  ? 'bg-[#2563EB] text-white'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              All Reviewed ({enrichedCalibrations.length})
            </button>
            <button
              type="button"
              onClick={() => setOnlyDisagreements(true)}
              className={`px-3 py-1.5 rounded-md font-medium transition-colors ${
                onlyDisagreements
                  ? 'bg-[#2563EB] text-white'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Disagreements Only (
              {enrichedCalibrations.filter((item) => item.hasDisagreement).length})
            </button>
          </div>
        </div>

        <div className="bg-white/80 backdrop-blur-[18px] border border-[#E2E8F0]/80 rounded-[16px] shadow-[0_4px_20px_-6px_rgba(15,23,42,0.05)] overflow-hidden">
          {visibleCalibrations.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-500">
              {onlyDisagreements
                ? 'No human vs. auto disagreements recorded.'
                : 'No human calibration reviews submitted yet. Click "Add Review" on any call in Call Evaluations to submit a verdict.'}
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/70 text-slate-500">
                    <th className="py-2.5 px-4 font-medium">Interaction</th>
                    <th className="py-2.5 px-4 font-medium">Previous Agent Output</th>
                    <th className="py-2.5 px-4 font-medium">Final Decision</th>
                    <th className="py-2.5 px-4 font-medium">Disagreed Metrics</th>
                    <th className="py-2.5 px-4 font-medium">Notes</th>
                    <th className="py-2.5 px-4 font-medium text-right">Reviewed At</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {visibleCalibrations.map((item) => (
                    <tr
                      key={item.record.id || item.record.interaction_id}
                      className="hover:bg-slate-50/60"
                    >
                      <td className="py-3 px-4 whitespace-nowrap">
                        <button
                          type="button"
                          title={item.record.interaction_id}
                          onClick={() => onInspectInteraction(item.record.interaction_id)}
                          className="inline-flex items-center gap-1 font-mono text-[#2563EB] hover:underline font-medium"
                        >
                          {shortInteractionId(item.record.interaction_id)}
                          <ArrowUpRight className="w-3.5 h-3.5" />
                        </button>
                      </td>
                      <td className="py-3 px-4 whitespace-nowrap">
                        {item.autoDecision ? (
                          <div className="inline-flex items-center gap-1.5">
                            <DecisionBadge decision={item.autoDecision} />
                            {item.autoScore !== null && item.autoScore !== undefined && (
                              <span className="font-mono text-[11px] text-slate-500">
                                {formatScore(item.autoScore)}
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="py-3 px-4 whitespace-nowrap">
                        {item.finalVerdict ? (
                          <div className="inline-flex items-center gap-1.5">
                            <DecisionBadge decision={item.finalVerdict} />
                            {item.isOverride ? (
                              <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 text-[10px] font-medium">
                                Overridden
                              </span>
                            ) : (
                              <span className="inline-flex items-center gap-0.5 text-[10px] font-medium text-emerald-700">
                                <CheckCircle2 className="w-3 h-3" /> Confirmed
                              </span>
                            )}
                          </div>
                        ) : (
                          <span className="text-slate-400">—</span>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        {item.incorrectMetrics.length > 0 ? (
                          <div className="flex flex-wrap gap-1">
                            {item.incorrectMetrics.map((m) => (
                              <span
                                key={m.metric_name}
                                className="inline-flex items-center px-2 py-0.5 rounded text-[11px] bg-red-50 text-red-700 border border-red-200"
                              >
                                {formatMetricName(m.metric_name)}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="text-emerald-700 font-medium">All agreed</span>
                        )}
                      </td>
                      <td className="py-3 px-4 text-slate-600 max-w-xs truncate">
                        {item.firstNote || '—'}
                      </td>
                      <td className="py-3 px-4 text-right text-slate-500 whitespace-nowrap">
                        {formatDateTime(item.record.created_at)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
