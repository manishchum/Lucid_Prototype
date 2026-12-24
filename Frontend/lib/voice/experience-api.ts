import { fetchWithAuth } from '@/lib/fetch-with-auth';

const API_BASE = (process.env.NEXT_PUBLIC_BACKEND_URL || 'http://127.0.0.1:8000').replace(/\/+$/, '');

async function parseJsonOrThrow<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) {
        message = typeof errBody.detail === 'string' ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      const text = await res.text().catch(() => '');
      if (text) message = text;
    }
    throw new Error(message);
  }
  return res.json() as Promise<T>;
}

export interface VoiceExperienceCampaignCard {
  id: string;
  campaign_id: string;
  name: string;
  description: string | null;
  category: string;
  status: string;
  agent_name: string | null;
  agent_role: string | null;
  supported_languages: string[];
  estimated_duration_minutes: number | null;
  difficulty?: string | null;
  is_execution_ready: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export interface VoiceExperienceOverview {
  total_available_campaigns: number;
  active_campaigns: number;
  ready_for_execution: number;
  recently_added: number;
}

export interface VoiceExperienceListResponse {
  items: VoiceExperienceCampaignCard[];
  overview: VoiceExperienceOverview;
}

export interface VoiceExperienceCampaignDetail extends VoiceExperienceCampaignCard {
  business_context: string | null;
  primary_objective: string | null;
  target_persona: string | null;
  expected_scenario: string | null;
  communication_style: string | null;
  voice_characteristics: string | null;
  agent_introduction: string | null;
  timezone: string | null;
  starts_at: string | null;
  ends_at: string | null;
  schedule_summary: string | null;
  execution_notes: string[];
}

export interface OutboundRecipientInput {
  phone_number: string;
  name?: string;
  app_variables?: Record<string, string>;
}

export interface OutboundCampaignExecuteResponse {
  campaign_id: string;
  campaign_name: string;
  cohort_name: string;
  recipient_count: number;
  status: string;
  executed_at: string;
  message: string;
  provider_response: Record<string, unknown>;
}

export interface CampaignExecutionAnalyticsResponse {
  campaign_id: string;
  campaign_status: string;
  interactions: Array<Record<string, unknown>>;
  total_interactions: number;
}

export interface ExperienceCallLogItem {
  id: string;
  company_id: string;
  company_name: string | null;
  campaign_id: string | null;
  campaign_name: string | null;
  agent_id: string | null;
  interaction_id: string | null;
  cohort_id: string | null;
  status: string;
  attempted_at: string | null;
  end_time: string | null;
  duration_seconds?: number | null;
  language: string | null;
  message_count: number | null;
  avg_agent_latency: number | null;
  avg_user_latency: number | null;
  user_name?: string | null;
  user_contact: string | null;
  has_report?: boolean;
  raw: Record<string, unknown>;
}

export async function fetchExperienceCampaigns(
  companyId?: string
): Promise<VoiceExperienceListResponse> {
  const qs = companyId && companyId !== 'all' ? `?company_id=${encodeURIComponent(companyId)}` : '';
  const res = await fetchWithAuth(`${API_BASE}/api/voice/experience/campaigns${qs}`);
  return parseJsonOrThrow<VoiceExperienceListResponse>(res);
}

export async function fetchExperienceCampaignDetail(
  campaignId: string
): Promise<VoiceExperienceCampaignDetail> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}`
  );
  return parseJsonOrThrow<VoiceExperienceCampaignDetail>(res);
}

export async function executeOutboundCampaign(
  campaignId: string,
  payload: {
    cohort_name: string;
    recipients: OutboundRecipientInput[];
    confirm_execution: boolean;
  }
): Promise<OutboundCampaignExecuteResponse> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/execute`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return parseJsonOrThrow<OutboundCampaignExecuteResponse>(res);
}

export async function fetchCampaignExecutions(
  campaignId: string,
  companyId?: string
): Promise<CampaignExecutionAnalyticsResponse> {
  const qs = companyId && companyId !== 'all' ? `?company_id=${encodeURIComponent(companyId)}` : '';
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/executions${qs}`
  );
  return parseJsonOrThrow<CampaignExecutionAnalyticsResponse>(res);
}

export async function fetchExperienceCallLogs(
  companyId?: string,
  campaignId?: string
): Promise<{ items: ExperienceCallLogItem[]; total: number }> {
  const params = new URLSearchParams();
  if (companyId && companyId !== 'all') params.set('company_id', companyId);
  if (campaignId && campaignId !== 'all') params.set('campaign_id', campaignId);
  const qs = params.toString();
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/call-logs${qs ? `?${qs}` : ''}`
  );
  return parseJsonOrThrow<{ items: ExperienceCallLogItem[]; total: number }>(res);
}

export interface VoiceScenarioCriterion {
  name: string;
  description: string;
  weight: number;
}

export interface VoiceScenarioRecord {
  scenario_id: string | null;
  campaign_id: string;
  sarvam_campaign_id: string;
  title: string;
  description: string | null;
  learner_brief: string;
  ai_role: string;
  user_role: string;
  ai_personality: string | null;
  simulation_rules: string;
  evaluation_criteria: VoiceScenarioCriterion[];
  difficulty: 'Easy' | 'Medium' | 'Hard';
  tone: string;
  max_duration_minutes: number;
  configured_voice: string | null;
  voice_options: Array<{ id: string; name: string; description?: string; gender?: string }>;
  supported_languages: string[];
  agent_name: string | null;
  is_call_ready: boolean;
  user_phone?: string | null;
  masked_user_phone?: string | null;
}

export interface VoiceScenarioUpsertInput {
  title: string;
  description?: string | null;
  learner_brief: string;
  ai_role: string;
  user_role: string;
  ai_personality?: string | null;
  simulation_rules: string;
  evaluation_criteria: VoiceScenarioCriterion[];
  difficulty: 'Easy' | 'Medium' | 'Hard';
  tone: string;
  max_duration_minutes: number;
}

export interface CohortUserStatus {
  user_phone_number: string;
  user_identifier?: string | null;
  status: string;
  reason?: string | null;
}

export interface PracticeCallStartResponse {
  attempt_id: string | null;
  cohort_id?: string | null;
  campaign_id: string;
  agent_name: string;
  status: string;
  masked_phone: string;
  started_at: string;
  message: string;
  user_results?: CohortUserStatus[];
}

export interface PracticeCallStatusResponse {
  attempt_id: string;
  interaction_id: string | null;
  campaign_id: string;
  status: 'ringing' | 'connected' | 'completed' | 'failed' | 'cancelled';
  provider_status: string | null;
  duration_seconds: number | null;
  language: string | null;
  summary: string | null;
  outcome: string | null;
  transcript_turns: Array<{ speaker: string; text: string }>;
}

export async function fetchCampaignScenario(campaignId: string): Promise<VoiceScenarioRecord> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/scenario`
  );
  return parseJsonOrThrow<VoiceScenarioRecord>(res);
}

export async function saveCampaignScenario(
  campaignId: string,
  payload: VoiceScenarioUpsertInput
): Promise<VoiceScenarioRecord> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/scenario`,
    {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return parseJsonOrThrow<VoiceScenarioRecord>(res);
}

export async function deleteCampaignScenario(
  campaignId: string
): Promise<{ success: boolean; campaign_id: string }> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/scenario`,
    { method: 'DELETE' }
  );
  return parseJsonOrThrow<{ success: boolean; campaign_id: string }>(res);
}

export async function startPracticeCall(
  campaignId: string,
  payload: { phone_number: string; confirm_call: boolean; selected_voice?: string }
): Promise<PracticeCallStartResponse> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/call`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }
  );
  return parseJsonOrThrow<PracticeCallStartResponse>(res);
}

export async function fetchPracticeCallStatus(
  campaignId: string,
  attemptId: string
): Promise<PracticeCallStatusResponse> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/experience/campaigns/${encodeURIComponent(campaignId)}/calls/${encodeURIComponent(attemptId)}`
  );
  return parseJsonOrThrow<PracticeCallStatusResponse>(res);
}
