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

export interface VoiceReportKpis {
  total_calls: number;
  successful_calls: number;
  failed_calls: number;
  answered_calls: number;
  unanswered_calls: number;
  avg_duration_seconds: number;
  completion_rate: number;
  avg_performance_score: number | null;
}

export interface VoiceReportTrendPoint {
  date: string;
  total: number;
  successful: number;
  failed: number;
  inbound: number;
  outbound: number;
  avg_duration_seconds: number;
  avg_score: number | null;
}

export interface VoiceReportOutcomeItem {
  label: string;
  count: number;
}

export interface VoiceAgentPerformanceItem extends VoiceReportKpis {
  agent_id: string;
  agent_name: string;
  agent_type: string;
}

export interface VoiceReportSummaryResponse {
  kpis: VoiceReportKpis;
  previous_kpis: VoiceReportKpis | null;
  trends: VoiceReportTrendPoint[];
  outcomes: VoiceReportOutcomeItem[];
  agent_breakdown: VoiceAgentPerformanceItem[];
  filter_options: {
    agents: Array<{ id: string; name: string }>;
    campaigns: Array<{ id: string; name: string }>;
  };
}

export interface VoiceInteractionItem {
  id: string;
  source: string;
  interaction_id: string;
  attempt_id: string | null;
  agent_id: string;
  agent_name: string;
  direction: 'inbound' | 'outbound';
  campaign_id: string | null;
  campaign_name: string | null;
  deployment_id: string | null;
  user_name?: string | null;
  masked_phone?: string | null;
  contact_label: string;
  created_at: string | null;
  duration_seconds: number | null;
  status: string;
  connectivity_status: string | null;
  outcome: string | null;
  failure_reason: string | null;
  evaluation_score: number | null;
  has_summary: boolean;
  gemini_report_status?: string;
  has_recording: boolean;
}

export interface VoiceInteractionsResponse {
  items: VoiceInteractionItem[];
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface GeminiVoiceReportSections {
  executive_summary?: unknown;
  user_intent?: unknown;
  conversation_highlights?: unknown;
  key_findings?: unknown;
  sentiment_analysis?: unknown;
  call_outcome?: unknown;
  follow_up_recommendations?: unknown;
  overall_assessment?: unknown;
}

export interface VoiceInteractionDetail {
  id: string;
  interaction_id: string;
  user_name?: string | null;
  masked_phone?: string | null;
  agent_name: string;
  direction: 'inbound' | 'outbound';
  created_at: string | null;
  duration_seconds: number | null;
  status: string;
  connectivity_status: string | null;
  campaign_name: string | null;
  deployment_id: string | null;
  summary: string | null;
  outcome: string | null;
  failure_reason: string | null;
  gemini_report?: GeminiVoiceReportSections | null;
  transcript_turns: Array<{ speaker: string; text: string }>;
  recording_signed_url: string | null;
  output_variables: Record<string, unknown>;
  evaluation: {
    score: number | null;
    strengths: string[] | null;
    weaknesses: string[] | null;
    feedback: string | null;
  } | null;
}

export interface VoiceReportFilterParams {
  company_id?: string;
  start_date?: string;
  end_date?: string;
  agent_id?: string;
  direction?: string;
  campaign_id?: string;
  status?: string;
  search?: string;
  sort_by?: string;
  sort_dir?: 'asc' | 'desc';
  page?: number;
  page_size?: number;
}

function toQueryString(params: VoiceReportFilterParams): string {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== '' && v !== 'all') {
      sp.set(k, String(v));
    }
  });
  const s = sp.toString();
  return s ? `?${s}` : '';
}

export async function fetchVoiceReportSummary(
  params: VoiceReportFilterParams
): Promise<VoiceReportSummaryResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/reports/summary${toQueryString(params)}`);
  return parseJsonOrThrow<VoiceReportSummaryResponse>(res);
}

export async function fetchVoiceReportInteractions(
  params: VoiceReportFilterParams
): Promise<VoiceInteractionsResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/reports/interactions${toQueryString(params)}`);
  return parseJsonOrThrow<VoiceInteractionsResponse>(res);
}

export async function fetchVoiceReportInteractionDetail(
  recordId: string
): Promise<VoiceInteractionDetail> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/reports/interactions/${encodeURIComponent(recordId)}`
  );
  return parseJsonOrThrow<VoiceInteractionDetail>(res);
}
