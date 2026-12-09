from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator


class OutboundAgentRecord(BaseModel):
    """Normalized Lucid outbound agent record stored in public.outbound_agents."""

    id: str
    company_id: str
    provider: str = "sarvam"
    external_agent_id: str
    external_agent_name: str
    external_version: Optional[int] = None
    agent_status: str = "unknown"
    channel_type: str = "v2v"
    agent_config: Dict[str, Any] = Field(default_factory=dict)
    agent_metadata: Dict[str, Any] = Field(default_factory=dict)
    agent_classification: str = "draft_testing"
    available_versions: List[Dict[str, Any]] = Field(default_factory=list)
    deployment_associations: List[Dict[str, Any]] = Field(default_factory=list)
    campaign_associations: List[Dict[str, Any]] = Field(default_factory=list)
    discovery_source: str = "sarvam_rest"
    is_active: bool = True
    last_synced_at: Optional[datetime] = None
    created_by: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None


class OutboundAgentListResponse(BaseModel):
    items: List[OutboundAgentRecord]
    total: int
    offset: int = 0
    limit: int = 100
    more: bool = False
    counts_by_classification: Dict[str, int] = Field(default_factory=dict)


class AgentImportItem(BaseModel):
    """Normalized Sarvam agent payload for authoritative inventory import (e.g., from Sarvam MCP)."""

    app_id: str = Field(..., min_length=1, max_length=256)
    app_name: str = Field(..., min_length=1, max_length=256)
    app_version: Optional[int] = Field(default=None, ge=0)
    status: Optional[str] = None
    channel_type: str = Field(default="v2v", max_length=64)
    is_deployed: Optional[bool] = None
    versions: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=200)
    deployment_associations: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=100)
    campaign_associations: Optional[List[Dict[str, Any]]] = Field(default=None, max_length=200)
    voice: Optional[Dict[str, Any]] = None
    languages: Optional[Dict[str, Any]] = None
    variables: Optional[Dict[str, Any]] = None
    description: Optional[str] = Field(default=None, max_length=4000)
    discovery_source: str = Field(default="sarvam_mcp", max_length=64)
    raw_payload: Optional[Dict[str, Any]] = None

    @field_validator("app_id", "app_name", mode="before")
    @classmethod
    def _strip_non_empty(cls, v: Any) -> str:
        if not isinstance(v, str) or not v.strip():
            raise ValueError("Value must be a non-empty string")
        return v.strip()


class AgentImportRequest(BaseModel):
    agents: List[AgentImportItem] = Field(..., min_length=1, max_length=500)

    @field_validator("agents")
    @classmethod
    def _reject_duplicate_app_ids(cls, items: List[AgentImportItem]) -> List[AgentImportItem]:
        seen = set()
        for item in items:
            if item.app_id in seen:
                raise ValueError(f"Duplicate app_id in import payload: {item.app_id}")
            seen.add(item.app_id)
        return items


class AgentImportResponse(BaseModel):
    imported_count: int
    created_count: int
    updated_count: int
    skipped_count: int = 0
    failed_count: int = 0
    linked_campaigns_count: int
    failed_links_count: int = 0
    items: List[OutboundAgentRecord]
    synced_at: datetime


class SyncEntityCounts(BaseModel):
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    skipped: int = 0
    failed: int = 0


class VoiceSyncResponse(BaseModel):
    agents: SyncEntityCounts
    campaigns: SyncEntityCounts
    synced_at: datetime


class SarvamScheduleConfig(BaseModel):
    timezone: Optional[str] = None
    allowed_start_time: Optional[str] = None
    allowed_end_time: Optional[str] = None
    allowed_days: List[str] = Field(default_factory=list)


class SarvamConnectionSummary(BaseModel):
    connection_id: Optional[str] = None
    phone_numbers_count: int = 0
    masked_phone_numbers: List[str] = Field(default_factory=list)
    weight: Optional[int] = None


class AgentSyncResponse(BaseModel):
    synced_count: int
    created_count: int
    updated_count: int
    items: List[OutboundAgentRecord]
    synced_at: datetime


class OutboundCampaignSummary(BaseModel):
    """Normalized outbound campaign persisted in Supabase and enriched with Lucid agent link."""

    id: Optional[str] = None
    campaign_id: str
    name: str
    description: Optional[str] = None
    provider: str = "sarvam"
    status: str
    app_id: Optional[str] = None
    app_type: Optional[str] = None
    app_version: Optional[int] = None
    start_timestamp: Optional[str] = None
    end_timestamp: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    last_synced_at: Optional[datetime] = None
    allowed_schedule: Optional[SarvamScheduleConfig] = None
    linked_agent: Optional[OutboundAgentRecord] = None
    is_agent_linked: bool = False


class OutboundCampaignDetail(OutboundCampaignSummary):
    """Detailed outbound campaign view persisted in Supabase."""

    attempts_per_second: Optional[float] = None
    connection_configs: List[SarvamConnectionSummary] = Field(default_factory=list)
    retry_config: Dict[str, Any] = Field(default_factory=dict)
    stats: Dict[str, Any] = Field(default_factory=dict)
    cohorts: List[Dict[str, Any]] = Field(default_factory=list)
    provider_metadata: Dict[str, Any] = Field(default_factory=dict)
    raw_sarvam_response: Optional[Dict[str, Any]] = None
    actions_available: List[str] = Field(default_factory=list)


class OutboundCampaignListSummary(BaseModel):
    total_campaigns: int = 0
    active_campaigns: int = 0
    paused_campaigns: int = 0
    total_agents: int = 0


class OutboundCampaignListResponse(BaseModel):
    items: List[OutboundCampaignSummary]
    total: int
    offset: int = 0
    limit: int = 50
    more: bool = False
    summary: OutboundCampaignListSummary


class CampaignLinkedAgentResponse(BaseModel):
    campaign_id: str
    external_agent_id: Optional[str] = None
    is_linked: bool
    agent: Optional[OutboundAgentRecord] = None
    external_agent_details: Optional[Dict[str, Any]] = None
