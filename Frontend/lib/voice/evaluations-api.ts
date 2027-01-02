import { fetchWithAuth } from '@/lib/fetch-with-auth';

const API_BASE = (process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');

async function parseJsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (body?.detail) {
        message = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail);
      }
    } catch {
      const txt = await res.text().catch(() => '');
      if (txt) message = txt;
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export type EvaluationDecision = 'PASS' | 'FAIL' | 'INCONCLUSIVE' | 'REVIEW_REQUIRED';
export type Severity = 'critical' | 'high' | 'medium' | 'low';
export type Attribution =
  | 'agent'
  | 'prompt'
  | 'configuration'
  | 'data'
  | 'candidate'
  | 'evaluator'
  | 'unknown';
export type HumanVerdict = 'correct' | 'incorrect' | 'inconclusive';

export interface FailureFinding {
  finding_id: string;
  failure_category: string;
  failure_subcategory: string;
  severity: Severity;
  confidence: number;
  metric_name: string;
  description: string;
  transcript_evidence: string[];
  turn_reference?: string | null;
  expected_behavior: string;
  actual_behavior: string;
  root_cause: string;
  recommended_action: string;
  attribution: Attribution;
}

export interface DeterministicCheckResult {
  check_name: string;
  passed: boolean;
  severity: 'critical' | 'warning' | 'info';
  message: string;
  details: Record<string, unknown>;
}

export interface MetricResult {
  metric_name: string;
  score: number | null;
  threshold: number;
  passed: boolean | null;
  status: 'PASS' | 'FAIL' | 'INCONCLUSIVE' | 'ERROR';
  inconclusive: boolean;
  confidence: number;
  reason: string;
  evidence: string[];
  findings: FailureFinding[];
  error?: string | null;
}

export interface InteractionEvaluationResult {
  interaction_id: string;
  execution_id?: string | null;
  company_id?: string | null;
  agent_id?: string | null;
  agent_name?: string | null;
  campaign_id?: string | null;
  campaign_name?: string | null;
  user_name?: string | null;
  duration_seconds?: number | null;
  call_at?: string | null;
  profile_name: string;
  profile_version: string;
  evaluator_version: string;
  judge_model: string;
  status: 'pending' | 'running' | 'completed' | 'failed' | 'inconclusive';
  decision: EvaluationDecision;
  overall_passed: boolean | null;
  overall_score?: number | null;
  confidence: number;
  early_disconnect: boolean;
  deterministic_passed: boolean;
  deterministic_checks: DeterministicCheckResult[];
  metric_results: MetricResult[];
  findings: FailureFinding[];
  review_reasons: string[];
  critical_violations: string[];
  skipped_questions: string[];
  error_message?: string | null;
  evaluated_at: string;
}

export interface EvaluationResultsPageResponse {
  items: InteractionEvaluationResult[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface TranscriptTurn {
  turn_id: number;
  role: 'assistant' | 'user' | 'system';
  content: string;
  language_name?: string | null;
  timestamp?: string | null;
}

export interface InteractionEvaluationDetailResponse {
  latest: InteractionEvaluationResult;
  versions: InteractionEvaluationResult[];
  transcript: TranscriptTurn[];
  duration_seconds?: number | null;
  call_summary?: string | null;
  extracted_variables?: Record<string, unknown>;
  signed_recording_url?: string | null;
}

export interface EvaluationSummaryResponse {
  run_id?: string | null;
  evaluator_version: string;
  total_calls: number;
  completed_calls: number;
  failed_evaluation_calls: number;
  inconclusive_calls: number;
  review_required_calls: number;
  passed_calls: number;
  failed_calls: number;
  pass_rate: number;
  metric_averages: Record<string, number>;
  metric_performance: Record<
    string,
    {
      average_score: number | null;
      failure_count: number;
      inconclusive_count: number;
      average_confidence: number | null;
      common_failure_reasons: string[];
    }
  >;
  metric_failure_counts: Record<string, number>;
  deterministic_failure_counts: Record<string, number>;
  critical_guardrail_violations: Array<{
    interaction_id: string;
    agent_id?: string | null;
    campaign_id?: string | null;
    score?: number | null;
    reason: string;
    evidence?: string[];
  }>;
  critical_findings: Array<{
    issue: string;
    category: string;
    severity: Severity;
    affected_calls: number;
    affected_agents: string[];
    affected_campaigns: string[];
    evidence: string[];
    attribution: Attribution;
    attribution_confidence: number;
    recommended_action: string;
  }>;
  root_cause_analysis: Record<
    string,
    Array<{
      issue: string;
      category: string;
      frequency: number;
      attribution_confidence: number;
      status: 'confirmed' | 'hypothesis';
      root_cause: string;
      recommended_action: string;
    }>
  >;
  recurring_issues: Array<{
    issue: string;
    category: string;
    severity: Severity;
    affected_calls: number;
    affected_agents: string[];
    affected_campaigns: string[];
    evidence: string[];
    attribution: Attribution;
    attribution_confidence: number;
    recommended_action: string;
  }>;
  by_agent: Record<
    string,
    {
      agent_name: string;
      total: number;
      passed: number;
      failed: number;
      inconclusive: number;
      review_required: number;
    }
  >;
  by_campaign: Record<
    string,
    {
      campaign_name: string;
      total: number;
      passed: number;
      failed: number;
      inconclusive: number;
      review_required: number;
    }
  >;
}

export interface EvaluationRunRecord {
  id: string;
  company_id: string;
  agent_id?: string | null;
  campaign_id?: string | null;
  profile_name: string;
  profile_version: string;
  judge_model: string;
  trigger_type: string;
  status: 'pending' | 'running' | 'completed' | 'failed';
  total_interactions: number;
  completed_interactions: number;
  failed_interactions: number;
  passed_interactions: number;
  pass_rate?: number | null;
  error_message?: string | null;
  started_at?: string | null;
  completed_at?: string | null;
  created_at: string;
}

export interface MetricRuleConfig {
  id?: string;
  metric_name: string;
  display_name?: string | null;
  description?: string | null;
  is_active?: boolean;
  enabled?: boolean;
  evaluator_type: 'llm_transcript' | 'summary_comparison' | 'audio';
  prompt: string;
  threshold: number;
  blocking: boolean;
  severity_on_fail: Severity;
  failure_category: string;
  sort_order?: number;
  judge_provider?: string | null;
  judge_model?: string | null;
}

export interface EvaluationProfileConfig {
  id?: string;
  name: string;
  version: string;
  agent_id?: string | null;
  campaign_id?: string | null;
  expected_brand_name?: string | null;
  agent_prompt?: string | null;
  guardrails: string[];
  required_questions: string[];
  expected_flow_steps: string[];
  language_requirements?: string | null;
  summary_required_fields: string[];
  thresholds: Record<string, number>;
  judge_provider?: string | null;
  judge_model?: string | null;
  metrics_config?: MetricRuleConfig[];
  is_active?: boolean;
}

export interface HumanMetricReviewInput {
  metric_name: string;
  human_verdict: HumanVerdict;
  human_passed?: boolean | null;
  human_severity?: Severity | null;
  human_category?: string | null;
  notes?: string | null;
}

export interface CalibrationReport {
  evaluator_version: string;
  total_reviewed_calls: number;
  total_reviewed_metrics: number;
  agreement_rate: number;
  false_positive_rate: number;
  false_negative_rate: number;
  per_metric_stats: Record<
    string,
    {
      reviewed: number;
      agreements: number;
      false_positives: number;
      false_negatives: number;
      inconclusive_by_human: number;
      agreement_rate: number;
    }
  >;
  over_scoring_metrics: string[];
  under_scoring_metrics: string[];
  recommendations: string[];
}

export interface CalibrationRecord {
  id?: string;
  interaction_id: string;
  evaluator_version: string;
  reviewer_id?: string | null;
  metric_reviews: HumanMetricReviewInput[];
  overall_human_decision?: EvaluationDecision | null;
  created_at: string;
}

export type EvaluationSelectionMode =
  | 'unevaluated_only'
  | 'latest'
  | 'batch_offset'
  | 'random_sample'
  | 'even_spread';

export interface BatchPreviewItem {
  batch_index: number;
  label: string;
  offset: number;
  limit: number;
  already_evaluated: number;
  unevaluated: number;
}

export interface BatchPreviewResponse {
  total_eligible: number;
  already_evaluated: number;
  unevaluated: number;
  campaigns: Array<{
    campaign_id: string;
    total_eligible: number;
    already_evaluated: number;
    unevaluated: number;
  }>;
  batches: BatchPreviewItem[];
}

export interface TriggerEvaluationPayload {
  interaction_id?: string;
  interaction_ids?: string[];
  app_id?: string;
  campaign_id?: string;
  start_datetime?: string;
  end_datetime?: string;
  limit?: number;
  offset?: number;
  selection_mode?: EvaluationSelectionMode;
  sample_percent?: number;
  force_rerun?: boolean;
  profile?: EvaluationProfileConfig;
}

export async function fetchEvaluationResults(params: {
  agent_id?: string;
  campaign_id?: string;
  decision?: string;
  date_from?: string;
  date_to?: string;
  search?: string;
  sort_by?: string;
  sort_dir?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
} = {}): Promise<EvaluationResultsPageResponse> {
  const qs = new URLSearchParams();
  if (params.agent_id && params.agent_id !== 'all') qs.set('agent_id', params.agent_id);
  if (params.campaign_id && params.campaign_id !== 'all') qs.set('campaign_id', params.campaign_id);
  if (params.decision && params.decision !== 'all') qs.set('decision', params.decision);
  if (params.date_from) qs.set('date_from', params.date_from);
  if (params.date_to) qs.set('date_to', params.date_to);
  if (params.search && params.search.trim()) qs.set('search', params.search.trim());
  if (params.sort_by) qs.set('sort_by', params.sort_by);
  if (params.sort_dir) qs.set('sort_dir', params.sort_dir);
  if (params.page) qs.set('page', String(params.page));
  if (params.page_size) qs.set('page_size', String(params.page_size));
  const query = qs.toString();
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/results${query ? `?${query}` : ''}`);
  return parseJsonOrThrow<EvaluationResultsPageResponse>(res);
}

export async function fetchInteractionEvaluationDetail(
  interactionId: string,
  appId?: string | null
): Promise<InteractionEvaluationDetailResponse> {
  const qs = appId ? `?app_id=${encodeURIComponent(appId)}` : '';
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/results/${encodeURIComponent(interactionId)}${qs}`
  );
  return parseJsonOrThrow<InteractionEvaluationDetailResponse>(res);
}

export async function fetchEvaluationRecordingBlobUrl(
  interactionId: string,
  appId?: string | null
): Promise<string | null> {
  const qs = appId ? `?app_id=${encodeURIComponent(appId)}` : '';
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/recording/${encodeURIComponent(interactionId)}${qs}`
  );
  if (res.status === 404) return null;
  if (!res.ok) {
    throw new Error(`Failed to fetch recording (${res.status})`);
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function fetchEvaluationSummary(params: {
  agent_id?: string;
  campaign_id?: string;
  date_from?: string;
  date_to?: string;
} = {}): Promise<EvaluationSummaryResponse> {
  const qs = new URLSearchParams();
  if (params.agent_id && params.agent_id !== 'all') qs.set('agent_id', params.agent_id);
  if (params.campaign_id && params.campaign_id !== 'all') qs.set('campaign_id', params.campaign_id);
  if (params.date_from) qs.set('date_from', params.date_from);
  if (params.date_to) qs.set('date_to', params.date_to);
  const query = qs.toString();
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/summary${query ? `?${query}` : ''}`);
  return parseJsonOrThrow<EvaluationSummaryResponse>(res);
}

export async function previewEvaluationBatch(params: {
  app_id: string;
  campaign_id?: string;
  start_datetime?: string;
  end_datetime?: string;
  profile_name?: string;
  profile_version?: string;
}): Promise<BatchPreviewResponse> {
  const qs = new URLSearchParams({ app_id: params.app_id });
  if (params.campaign_id) qs.set('campaign_id', params.campaign_id);
  if (params.start_datetime) qs.set('start_datetime', params.start_datetime);
  if (params.end_datetime) qs.set('end_datetime', params.end_datetime);
  if (params.profile_name) qs.set('profile_name', params.profile_name);
  if (params.profile_version) qs.set('profile_version', params.profile_version);
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/preview-batch?${qs.toString()}`);
  return parseJsonOrThrow<BatchPreviewResponse>(res);
}

export async function triggerEvaluationRun(
  payload: TriggerEvaluationPayload
): Promise<{ ok: boolean; run_id: string; status: string; dispatch: string }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/runs`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow(res);
}

export async function fetchEvaluationRuns(limit = 20): Promise<{ runs: EvaluationRunRecord[] }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/runs?limit=${limit}`);
  return parseJsonOrThrow(res);
}

export async function fetchEvaluationRunDetail(
  runId: string
): Promise<{ run: EvaluationRunRecord; results: unknown[] }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/runs/${encodeURIComponent(runId)}`);
  return parseJsonOrThrow(res);
}

export async function submitCalibrationReview(payload: {
  interaction_id: string;
  evaluator_version?: string;
  metric_reviews: HumanMetricReviewInput[];
  overall_human_decision?: EvaluationDecision;
}): Promise<{ ok: boolean; calibration: CalibrationRecord }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/calibrations`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow(res);
}

export async function fetchCalibrationReport(
  evaluatorVersion = '2.0.0'
): Promise<{
  report: CalibrationReport;
  calibrations: CalibrationRecord[];
  auto_decisions?: Record<string, { decision: EvaluationDecision; overall_score?: number | null }>;
}> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/calibrations?evaluator_version=${encodeURIComponent(evaluatorVersion)}`
  );
  return parseJsonOrThrow(res);
}

export async function fetchEvaluationProfiles(): Promise<{
  default_profile: EvaluationProfileConfig;
  profiles: EvaluationProfileConfig[];
}> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/profiles`);
  return parseJsonOrThrow(res);
}

export async function createEvaluationProfile(
  payload: EvaluationProfileConfig
): Promise<{ ok: boolean; profile: EvaluationProfileConfig }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/profiles`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow(res);
}

export async function updateEvaluationProfile(
  profileId: string,
  payload: EvaluationProfileConfig
): Promise<{ ok: boolean; profile: EvaluationProfileConfig }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/profiles/${encodeURIComponent(profileId)}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return parseJsonOrThrow(res);
}

export async function deleteEvaluationProfile(profileId: string): Promise<{ ok: boolean }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/profiles/${encodeURIComponent(profileId)}`,
    { method: 'DELETE' }
  );
  return parseJsonOrThrow(res);
}

export async function fetchEvaluationMetrics(
  activeOnly = false
): Promise<{ metrics: MetricRuleConfig[] }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/metrics?active_only=${activeOnly ? 'true' : 'false'}`
  );
  return parseJsonOrThrow(res);
}

export async function createEvaluationMetric(
  payload: MetricRuleConfig
): Promise<{ ok: boolean; metric: MetricRuleConfig }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/metrics`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      ...payload,
      display_name: payload.display_name || payload.metric_name,
      is_active: payload.is_active ?? payload.enabled ?? true,
    }),
  });
  return parseJsonOrThrow(res);
}

export async function updateEvaluationMetric(
  metricId: string,
  payload: MetricRuleConfig
): Promise<{ ok: boolean; metric: MetricRuleConfig }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/metrics/${encodeURIComponent(metricId)}`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        ...payload,
        display_name: payload.display_name || payload.metric_name,
        is_active: payload.is_active ?? payload.enabled ?? true,
      }),
    }
  );
  return parseJsonOrThrow(res);
}

export async function deleteEvaluationMetric(metricId: string): Promise<{ ok: boolean }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/evaluations/metrics/${encodeURIComponent(metricId)}`,
    { method: 'DELETE' }
  );
  return parseJsonOrThrow(res);
}

export interface SimulationItem {
  persona_key: string;
  persona_label: string;
  turns: TranscriptTurn[];
  evaluation: InteractionEvaluationResult;
}

export async function runAdversarialSimulation(payload: {
  personas: string[];
  custom_persona?: string;
  custom_personas?: string[];
  system_prompt: string;
  brand_name?: string;
  campaign_id?: string;
  campaign_name?: string;
}): Promise<{ items: SimulationItem[]; total: number }> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/simulate`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<{ items: SimulationItem[]; total: number }>(res);
}

export interface RegressionMetricItem {
  metric_name: string;
  score: number | null;
  passed: boolean | null;
  status: string;
  reason?: string;
}

export interface RegressionGateResponse {
  total_tested: number;
  baseline_pass_rate: number;
  candidate_pass_rate: number;
  fixed_count: number;
  regressed_count: number;
  gate_passed: boolean;
  metric_deltas: Record<string, number>;
  items: Array<{
    interaction_id: string;
    baseline_decision: EvaluationDecision;
    baseline_score: number | null;
    baseline_reasons?: string[];
    baseline_metrics?: RegressionMetricItem[];
    candidate_decision: EvaluationDecision;
    candidate_score: number | null;
    candidate_reasons?: string[];
    candidate_metrics?: RegressionMetricItem[];
    status_change: 'fixed' | 'regressed' | 'unchanged';
  }>;
}

export async function runRegressionGate(payload: {
  campaign_id?: string;
  interaction_ids?: string[];
  candidate_prompt: string;
  expected_brand_name?: string;
  limit?: number;
}): Promise<RegressionGateResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/evaluations/regression`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  return parseJsonOrThrow<RegressionGateResponse>(res);
}
