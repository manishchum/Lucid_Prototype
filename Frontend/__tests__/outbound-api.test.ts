/**
 * @jest-environment node
 * Verifies that Frontend outbound-api.ts calls only Lucid backend endpoints
 * (never Sarvam directly) and separates sync (POST /api/voice/sync) from reads (GET).
 */

import {
  fetchOutboundAgents,
  fetchOutboundCampaigns,
  syncSarvamVoiceData,
} from '@/lib/voice/outbound-api';

jest.mock('@/lib/fetch-with-auth', () => ({
  fetchWithAuth: jest.fn(),
}));

import { fetchWithAuth } from '@/lib/fetch-with-auth';

const mockFetchWithAuth = fetchWithAuth as jest.MockedFunction<typeof fetchWithAuth>;

describe('outbound-api client', () => {
  beforeEach(() => {
    mockFetchWithAuth.mockReset();
  });

  it('fetchOutboundCampaigns calls GET /api/voice/campaigns and never Sarvam', async () => {
    mockFetchWithAuth.mockResolvedValue({
      ok: true,
      json: async () => ({
        items: [],
        total: 0,
        offset: 0,
        limit: 50,
        more: false,
        summary: { total_campaigns: 0, active_campaigns: 0, paused_campaigns: 0, total_agents: 0 },
      }),
    } as Response);

    await fetchOutboundCampaigns({ status: 'active', search: 'test' });

    expect(mockFetchWithAuth).toHaveBeenCalledTimes(1);
    const [url, options] = mockFetchWithAuth.mock.calls[0];
    expect(url).toContain('/api/voice/campaigns?status=active&search=test');
    expect(url).not.toContain('sarvam.ai');
    expect(options).toBeUndefined();
  });

  it('fetchOutboundAgents calls GET /api/voice/agents and never Sarvam', async () => {
    mockFetchWithAuth.mockResolvedValue({
      ok: true,
      json: async () => ({ items: [], total: 0 }),
    } as Response);

    await fetchOutboundAgents();

    expect(mockFetchWithAuth).toHaveBeenCalledTimes(1);
    const [url] = mockFetchWithAuth.mock.calls[0];
    expect(url).toContain('/api/voice/agents');
    expect(url).not.toContain('sarvam.ai');
  });

  it('syncSarvamVoiceData triggers POST /api/voice/sync', async () => {
    mockFetchWithAuth.mockResolvedValue({
      ok: true,
      json: async () => ({
        agents: { fetched: 3, inserted: 3, updated: 0, skipped: 0, failed: 0 },
        campaigns: { fetched: 8, inserted: 8, updated: 0, skipped: 0, failed: 0 },
        synced_at: '2026-12-08T00:00:00Z',
      }),
    } as Response);

    const res = await syncSarvamVoiceData();

    expect(mockFetchWithAuth).toHaveBeenCalledTimes(1);
    const [url, options] = mockFetchWithAuth.mock.calls[0];
    expect(url).toContain('/api/voice/sync');
    expect(url).not.toContain('sarvam.ai');
    expect(options?.method).toBe('POST');
    expect(res.campaigns.inserted).toBe(8);
    expect(res.agents.inserted).toBe(3);
  });
});
