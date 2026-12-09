import { fetchWithAuth } from '@/lib/fetch-with-auth';
import type {
  AgentSyncResponse,
  CampaignLinkedAgentResponse,
  OutboundAgentListResponse,
  OutboundCampaignDetail,
  OutboundCampaignListResponse,
  VoiceSyncResponse,
} from '@/types/outbound-campaigns';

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

export interface FetchCampaignsParams {
  status?: string;
  search?: string;
  agent_id?: string;
  offset?: number;
  limit?: number;
}

export async function fetchOutboundCampaigns(
  params: FetchCampaignsParams = {}
): Promise<OutboundCampaignListResponse> {
  const qs = new URLSearchParams();
  if (params.status && params.status !== 'all') qs.set('status', params.status);
  if (params.search && params.search.trim()) qs.set('search', params.search.trim());
  if (params.agent_id && params.agent_id !== 'all') qs.set('agent_id', params.agent_id);
  if (typeof params.offset === 'number') qs.set('offset', String(params.offset));
  if (typeof params.limit === 'number') qs.set('limit', String(params.limit));

  const queryStr = qs.toString();
  const url = `${API_BASE}/api/voice/campaigns${queryStr ? `?${queryStr}` : ''}`;
  const res = await fetchWithAuth(url);
  return parseJsonOrThrow<OutboundCampaignListResponse>(res);
}

export async function fetchOutboundCampaignDetail(
  campaignId: string
): Promise<OutboundCampaignDetail> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/campaigns/${encodeURIComponent(campaignId)}`
  );
  return parseJsonOrThrow<OutboundCampaignDetail>(res);
}

export async function fetchCampaignLinkedAgent(
  campaignId: string
): Promise<CampaignLinkedAgentResponse> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/campaigns/${encodeURIComponent(campaignId)}/agent`
  );
  return parseJsonOrThrow<CampaignLinkedAgentResponse>(res);
}

export async function fetchOutboundAgents(
  classification?: string
): Promise<OutboundAgentListResponse> {
  const qs = new URLSearchParams();
  if (classification && classification !== 'all') {
    qs.set('classification', classification);
  }
  const queryStr = qs.toString();
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/agents${queryStr ? `?${queryStr}` : ''}`
  );
  return parseJsonOrThrow<OutboundAgentListResponse>(res);
}

export async function syncSarvamAgents(): Promise<AgentSyncResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/agents/sync`, {
    method: 'POST',
  });
  return parseJsonOrThrow<AgentSyncResponse>(res);
}

export async function syncSarvamVoiceData(): Promise<VoiceSyncResponse> {
  const res = await fetchWithAuth(`${API_BASE}/api/voice/sync`, {
    method: 'POST',
  });
  return parseJsonOrThrow<VoiceSyncResponse>(res);
}

export async function listAgentInteractions(agentId: string): Promise<Record<string, unknown>> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/operations/agents/${encodeURIComponent(agentId)}/interactions`
  );
  return parseJsonOrThrow<Record<string, unknown>>(res);
}

export async function getAgentTranscript(
  agentId: string,
  interactionId: string
): Promise<Record<string, unknown>> {
  const res = await fetchWithAuth(
    `${API_BASE}/api/voice/operations/agents/${encodeURIComponent(agentId)}/transcripts/${encodeURIComponent(interactionId)}`
  );
  return parseJsonOrThrow<Record<string, unknown>>(res);
}
