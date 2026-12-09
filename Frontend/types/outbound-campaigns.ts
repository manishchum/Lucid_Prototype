export type AgentClassification =
  | 'draft_testing'
  | 'committed'
  | 'deployed'
  | 'campaign_associated';

export interface OutboundAgentRecord {
  id: string;
  company_id: string;
  provider: string;
  external_agent_id: string;
  external_agent_name: string;
  external_version: number | null;
  agent_status: string;
  channel_type: string;
  agent_config: Record<string, unknown>;
  agent_metadata?: Record<string, unknown>;
  agent_classification?: AgentClassification;
  available_versions?: Array<Record<string, unknown>>;
  deployment_associations?: Array<Record<string, unknown>>;
  campaign_associations?: Array<Record<string, unknown>>;
  discovery_source?: string;
  is_active: boolean;
  last_synced_at: string | null;
  created_by: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface OutboundAgentListResponse {
  items: OutboundAgentRecord[];
  total: number;
  offset?: number;
  limit?: number;
  more?: boolean;
  counts_by_classification?: Record<string, number>;
}

export interface SyncEntityCounts {
  fetched: number;
  inserted: number;
  updated: number;
  skipped: number;
  failed: number;
}

export interface VoiceSyncResponse {
  agents: SyncEntityCounts;
  campaigns: SyncEntityCounts;
  synced_at: string;
}

export interface AgentSyncResponse {
  synced_count: number;
  created_count: number;
  updated_count: number;
  items: OutboundAgentRecord[];
  synced_at: string;
}

export interface SarvamScheduleConfig {
  timezone: string | null;
  allowed_start_time: string | null;
  allowed_end_time: string | null;
  allowed_days: string[];
}

export interface SarvamConnectionSummary {
  connection_id: string | null;
  phone_numbers_count: number;
  masked_phone_numbers: string[];
  weight: number | null;
}

export interface OutboundCampaignSummary {
  id?: string | null;
  campaign_id: string;
  name: string;
  description: string | null;
  provider: string;
  status: string;
  app_id: string | null;
  app_type: string | null;
  app_version: number | null;
  start_timestamp: string | null;
  end_timestamp: string | null;
  created_at: string | null;
  updated_at: string | null;
  last_synced_at?: string | null;
  allowed_schedule: SarvamScheduleConfig | null;
  linked_agent: OutboundAgentRecord | null;
  is_agent_linked: boolean;
}

export interface OutboundCampaignDetail extends OutboundCampaignSummary {
  attempts_per_second: number | null;
  connection_configs: SarvamConnectionSummary[];
  retry_config: Record<string, unknown>;
  stats: Record<string, unknown>;
  cohorts?: Array<Record<string, unknown>>;
  provider_metadata?: Record<string, unknown>;
  raw_sarvam_response?: Record<string, unknown> | null;
  actions_available: string[];
}

export interface OutboundCampaignListSummary {
  total_campaigns: number;
  active_campaigns: number;
  paused_campaigns: number;
  total_agents: number;
}

export interface OutboundCampaignListResponse {
  items: OutboundCampaignSummary[];
  total: number;
  offset: number;
  limit: number;
  more: boolean;
  summary: OutboundCampaignListSummary;
}

export interface CampaignLinkedAgentResponse {
  campaign_id: string;
  external_agent_id: string | null;
  is_linked: boolean;
  agent: OutboundAgentRecord | null;
  external_agent_details: Record<string, unknown> | null;
}
