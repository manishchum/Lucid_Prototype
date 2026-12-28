from __future__ import annotations

from datetime import datetime, timezone
import logging
from typing import Any, Dict, List, Optional, Tuple
import uuid
from fastapi import HTTPException

from utils.supabase_client import supabase, supabase_admin
from .sanitizer import sanitize_provider_payload
from .sarvam_service import SarvamAPIError, SarvamService
from .schemas import (
    AgentImportItem,
    AgentImportResponse,
    AgentSyncResponse,
    CampaignLinkedAgentResponse,
    OutboundAgentListResponse,
    OutboundAgentRecord,
    OutboundCampaignDetail,
    OutboundCampaignListResponse,
    OutboundCampaignListSummary,
    OutboundCampaignSummary,
    SarvamConnectionSummary,
    SarvamScheduleConfig,
    SyncEntityCounts,
    VoiceSyncResponse,
)

logger = logging.getLogger(__name__)

_DB_PAGE_SIZE = 500
_MAX_DB_PAGES = 50

_AUTHORITATIVE_AGENT_SOURCES = frozenset({"sarvam_mcp", "sarvam_apps_api"})
_AUTHORITATIVE_DEPLOYMENT_SOURCES = frozenset({"sarvam_mcp", "sarvam_apps_api", "sarvam_deployments_rest"})
_SOURCE_PRIORITY = {
    "sarvam_mcp": 4,
    "sarvam_apps_api": 3,
    "sarvam_deployments_rest": 2,
    "derived_from_campaigns": 1,
    "sarvam_rest": 1,
}


def _is_missing_table_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "pgrst205" in msg
        or "42p01" in msg
        or "does not exist" in msg
        or "could not find the table" in msg
    )


def _is_missing_column_error(exc: Exception) -> bool:
    return "pgrst204" in str(exc).lower() or "column" in str(exc).lower() and "does not exist" in str(exc).lower()


def _normalize_agent_status(raw_status: Optional[str]) -> str:
    if not raw_status or not str(raw_status).strip():
        return "unknown"
    val = str(raw_status).strip().lower()
    if val in ("active", "draft", "paused", "archived", "committed", "unknown"):
        return val
    return "unknown"


def _derive_agent_classification(
    *,
    is_deployed: bool,
    deployment_associations: List[Dict[str, Any]],
    campaign_associations: List[Dict[str, Any]],
    available_versions: List[Dict[str, Any]],
    sarvam_status: Optional[str],
) -> str:
    """Derive primary inventory classification with strict precedence:
    1. campaign_associated
    2. deployed
    3. committed
    4. draft_testing
    """
    if campaign_associations:
        return "campaign_associated"
    if is_deployed or deployment_associations:
        return "deployed"
    if any(str(v.get("status") or "").lower() == "committed" for v in available_versions) or (
        str(sarvam_status or "").lower() == "committed"
    ):
        return "committed"
    return "draft_testing"


def _merge_list_field(
    *,
    existing_val: List[Dict[str, Any]],
    incoming_val: Optional[List[Dict[str, Any]]],
    incoming_is_authoritative: bool,
) -> List[Dict[str, Any]]:
    """Merge list fields distinguishing None (absent), [] (explicit empty), and populated."""
    if incoming_val is None:
        return list(existing_val)
    if len(incoming_val) == 0:
        return [] if incoming_is_authoritative else list(existing_val)
    return list(incoming_val)


def _merge_discovery_source(existing_source: Optional[str], incoming_source: str) -> str:
    if not existing_source:
        return incoming_source
    if _SOURCE_PRIORITY.get(existing_source, 0) >= _SOURCE_PRIORITY.get(incoming_source, 0):
        return existing_source
    return incoming_source


def _row_to_agent(row: Dict[str, Any]) -> OutboundAgentRecord:
    meta = dict(row.get("agent_metadata") or {})
    return OutboundAgentRecord(
        id=str(row["id"]),
        company_id=str(row["company_id"]),
        provider=str(row.get("provider") or "sarvam"),
        external_agent_id=str(row["external_agent_id"]),
        external_agent_name=str(row["external_agent_name"]),
        external_version=row.get("external_version"),
        agent_status=str(row.get("agent_status") or "unknown"),
        channel_type=str(row.get("channel_type") or "v2v"),
        agent_config=sanitize_provider_payload(dict(row.get("agent_config") or {})),
        agent_metadata=sanitize_provider_payload(meta),
        agent_classification=str(
            row.get("agent_classification") or meta.get("agent_classification") or "draft_testing"
        ),
        available_versions=list(
            row.get("available_versions") if row.get("available_versions") is not None else meta.get("available_versions") or []
        ),
        deployment_associations=list(
            row.get("deployment_associations") if row.get("deployment_associations") is not None else meta.get("deployment_associations") or []
        ),
        campaign_associations=list(
            row.get("campaign_associations") if row.get("campaign_associations") is not None else meta.get("campaign_associations") or []
        ),
        discovery_source=str(
            row.get("discovery_source") or meta.get("source") or "sarvam_rest"
        ),
        is_active=bool(row.get("is_active", True)),
        last_synced_at=row.get("last_synced_at"),
        created_by=str(row["created_by"]) if row.get("created_by") else None,
        created_at=row.get("created_at"),
        updated_at=row.get("updated_at"),
    )


def _parse_schedule(raw: Any) -> Optional[SarvamScheduleConfig]:
    if not isinstance(raw, dict) or not raw:
        return None
    return SarvamScheduleConfig(
        timezone=raw.get("timezone"),
        allowed_start_time=raw.get("allowed_start_time"),
        allowed_end_time=raw.get("allowed_end_time"),
        allowed_days=list(raw.get("allowed_days") or []),
    )


def _row_to_campaign_summary(
    row: Dict[str, Any],
    agent_by_id: Dict[str, OutboundAgentRecord],
    agent_by_ext: Dict[str, OutboundAgentRecord],
) -> OutboundCampaignSummary:
    meta = dict(row.get("campaign_metadata") or {})
    linked: Optional[OutboundAgentRecord] = None
    if row.get("outbound_agent_id"):
        linked = agent_by_id.get(str(row["outbound_agent_id"]))
    if linked is None and row.get("sarvam_agent_id"):
        linked = agent_by_ext.get(str(row["sarvam_agent_id"]))

    return OutboundCampaignSummary(
        id=str(row["id"]),
        campaign_id=str(row["sarvam_campaign_id"]),
        name=str(row["campaign_name"]),
        description=row.get("description"),
        provider=str(row.get("provider") or "sarvam"),
        status=str(row.get("campaign_status") or "unknown").lower(),
        app_id=row.get("sarvam_agent_id"),
        app_type=meta.get("app_type"),
        app_version=row.get("sarvam_app_version"),
        start_timestamp=meta.get("start_timestamp"),
        end_timestamp=meta.get("end_timestamp"),
        created_at=meta.get("external_created_at") or (str(row["created_at"]) if row.get("created_at") else None),
        updated_at=meta.get("external_updated_at") or (str(row["updated_at"]) if row.get("updated_at") else None),
        last_synced_at=row.get("last_synced_at"),
        allowed_schedule=_parse_schedule(row.get("schedule_config")),
        linked_agent=linked,
        is_agent_linked=linked is not None,
    )


def _row_to_campaign_detail(
    row: Dict[str, Any],
    agent_by_id: Dict[str, OutboundAgentRecord],
    agent_by_ext: Dict[str, OutboundAgentRecord],
) -> OutboundCampaignDetail:
    summary = _row_to_campaign_summary(row, agent_by_id, agent_by_ext)
    meta = dict(row.get("campaign_metadata") or {})
    raw_conns = meta.get("connection_configs") or []
    connections = [
        SarvamConnectionSummary(**c) if isinstance(c, dict) else c
        for c in raw_conns
    ]
    raw_resp = (
        sanitize_provider_payload(dict(row["raw_sarvam_response"]))
        if isinstance(row.get("raw_sarvam_response"), dict)
        else None
    )
    return OutboundCampaignDetail(
        **summary.model_dump(),
        attempts_per_second=meta.get("attempts_per_second"),
        connection_configs=connections,
        retry_config=sanitize_provider_payload(dict(meta.get("retry_config") or {})),
        stats=sanitize_provider_payload(dict(meta.get("stats") or {})),
        cohorts=sanitize_provider_payload(list(meta.get("cohorts") or [])),
        provider_metadata=sanitize_provider_payload(dict(meta.get("provider_metadata") or {})),
        raw_sarvam_response=raw_resp,
        actions_available=list(meta.get("actions_available") or []),
    )


class VoiceService:
    """Manages Supabase-backed outbound_agents and outbound_campaigns, plus Sarvam sync."""

    def __init__(self, sarvam_service: Optional[SarvamService] = None) -> None:
        self.sarvam = sarvam_service or SarvamService()

    def _fetch_all_table_rows(
        self,
        table_name: str,
        company_id: str,
        *,
        active_only: bool = True,
        order_col: str = "created_at",
        order_desc: bool = False,
        extra_eq: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Paginate Supabase table reads so >1000 rows are never silently truncated."""
        rows: List[Dict[str, Any]] = []
        for page in range(_MAX_DB_PAGES):
            start = page * _DB_PAGE_SIZE
            end = start + _DB_PAGE_SIZE - 1
            query = supabase.table(table_name).select("*").eq("company_id", company_id)
            if active_only:
                query = query.eq("is_active", True)
            for col, val in (extra_eq or {}).items():
                query = query.eq(col, val)
            if hasattr(query, "order"):
                query = query.order(order_col, desc=order_desc)
            if hasattr(query, "range"):
                query = query.range(start, end)
            resp = query.execute()
            batch = resp.data or []
            rows.extend(batch)
            if len(batch) < _DB_PAGE_SIZE:
                break
        return rows

    # ------------------------------------------------------------------
    # Agents (Supabase-only reads)
    # ------------------------------------------------------------------
    def list_agents(
        self,
        company_id: str,
        classification: Optional[str] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> OutboundAgentListResponse:
        try:
            rows = self._fetch_all_table_rows(
                "outbound_agents",
                company_id,
                active_only=True,
                order_col="external_agent_name",
                order_desc=False,
            )
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound agents table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to query outbound_agents for company_id=%s", company_id)
            raise HTTPException(status_code=500, detail="Failed to query outbound agents.") from exc

        all_items = [_row_to_agent(r) for r in rows]
        counts_by_cls: Dict[str, int] = {
            "draft_testing": 0,
            "committed": 0,
            "deployed": 0,
            "campaign_associated": 0,
        }
        for a in all_items:
            counts_by_cls[a.agent_classification] = counts_by_cls.get(a.agent_classification, 0) + 1

        if classification and classification.lower() != "all":
            target = classification.lower()
            filtered = [a for a in all_items if a.agent_classification == target]
        else:
            filtered = all_items

        total_filtered = len(filtered)
        paged = filtered[offset : offset + limit]
        more = (offset + len(paged)) < total_filtered

        return OutboundAgentListResponse(
            items=paged,
            total=total_filtered,
            offset=offset,
            limit=limit,
            more=more,
            counts_by_classification=counts_by_cls,
        )

    def get_agent(self, company_id: str, agent_id: str) -> OutboundAgentRecord:
        is_uuid = False
        try:
            uuid.UUID(str(agent_id))
            is_uuid = True
        except (ValueError, TypeError, AttributeError):
            is_uuid = False

        resp = None
        try:
            if is_uuid:
                resp = (
                    supabase.table("outbound_agents")
                    .select("*")
                    .eq("company_id", company_id)
                    .eq("id", agent_id)
                    .maybe_single()
                    .execute()
                )
            if not resp or not resp.data:
                resp = (
                    supabase.table("outbound_agents")
                    .select("*")
                    .eq("company_id", company_id)
                    .eq("external_agent_id", agent_id)
                    .maybe_single()
                    .execute()
                )
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound agents table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to query outbound_agent id=%s company_id=%s", agent_id, company_id)
            raise HTTPException(status_code=500, detail="Failed to query outbound agent.") from exc

        if not resp or not resp.data:
            raise HTTPException(status_code=404, detail="Outbound agent not found")
        return _row_to_agent(resp.data)

    def _get_agent_maps(
        self, company_id: str
    ) -> Tuple[Dict[str, OutboundAgentRecord], Dict[str, OutboundAgentRecord]]:
        agents_resp = self.list_agents(company_id, offset=0, limit=_DB_PAGE_SIZE * _MAX_DB_PAGES)
        by_id = {a.id: a for a in agents_resp.items}
        by_ext = {a.external_agent_id: a for a in agents_resp.items}
        return by_id, by_ext

    # ------------------------------------------------------------------
    # Campaigns (Supabase-only reads — NEVER calls Sarvam)
    # ------------------------------------------------------------------
    async def list_campaigns(
        self,
        company_id: str,
        status: Optional[str] = None,
        search: Optional[str] = None,
        agent_id: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
    ) -> OutboundCampaignListResponse:
        """Read outbound campaigns exclusively from Supabase (never calls Sarvam)."""
        try:
            rows = self._fetch_all_table_rows(
                "outbound_campaigns",
                company_id,
                active_only=True,
                order_col="updated_at",
                order_desc=True,
            )
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound campaigns table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to query outbound_campaigns for company_id=%s", company_id)
            raise HTTPException(status_code=500, detail="Failed to query outbound campaigns.") from exc

        agent_by_id, agent_by_ext = self._get_agent_maps(company_id)
        all_campaigns = [
            _row_to_campaign_summary(row, agent_by_id, agent_by_ext)
            for row in rows
        ]

        summary = OutboundCampaignListSummary(
            total_campaigns=len(all_campaigns),
            active_campaigns=sum(1 for c in all_campaigns if c.status == "active"),
            paused_campaigns=sum(1 for c in all_campaigns if c.status == "paused"),
            total_agents=len(agent_by_id),
        )

        filtered = all_campaigns
        if status and status.lower() != "all":
            target_status = status.lower()
            filtered = [c for c in filtered if c.status == target_status]
        if agent_id and agent_id.lower() != "all":
            filtered = [
                c
                for c in filtered
                if (c.linked_agent and c.linked_agent.id == agent_id) or c.app_id == agent_id
            ]
        if search and search.strip():
            q = search.strip().lower()
            filtered = [
                c
                for c in filtered
                if q in c.name.lower() or q in c.campaign_id.lower()
            ]

        total_filtered = len(filtered)
        paged = filtered[offset : offset + limit]
        more = (offset + len(paged)) < total_filtered

        return OutboundCampaignListResponse(
            items=paged,
            total=total_filtered,
            offset=offset,
            limit=limit,
            more=more,
            summary=summary,
        )

    def _find_campaign_row(
        self,
        company_id: str,
        campaign_id: str,
        *,
        allow_any_company: bool = False,
    ) -> Dict[str, Any]:
        is_uuid = False
        try:
            uuid.UUID(str(campaign_id))
            is_uuid = True
        except (ValueError, TypeError, AttributeError):
            is_uuid = False

        try:
            resp = (
                supabase.table("outbound_campaigns")
                .select("*")
                .eq("company_id", company_id)
                .eq("sarvam_campaign_id", campaign_id)
                .maybe_single()
                .execute()
            )
            if resp and resp.data:
                return resp.data

            if is_uuid:
                resp_by_uuid = (
                    supabase.table("outbound_campaigns")
                    .select("*")
                    .eq("company_id", company_id)
                    .eq("id", campaign_id)
                    .maybe_single()
                    .execute()
                )
                if resp_by_uuid and resp_by_uuid.data:
                    return resp_by_uuid.data

            # Fallback for globally-synced campaigns assigned to this company via voice_agent_access
            access_resp = (
                supabase_admin.table("voice_agent_access")
                .select("campaign_id")
                .eq("company_id", company_id)
                .eq("access_type", "company")
                .eq("is_active", True)
                .execute()
            )
            assigned_ids = {
                str(r["campaign_id"]) for r in (access_resp.data or []) if r.get("campaign_id")
            }
            if assigned_ids:
                global_resp = (
                    supabase_admin.table("outbound_campaigns")
                    .select("*")
                    .eq("sarvam_campaign_id", campaign_id)
                    .limit(1)
                    .execute()
                )
                row = (global_resp.data or [None])[0] if global_resp else None
                if not row and is_uuid:
                    global_uuid_resp = (
                        supabase_admin.table("outbound_campaigns")
                        .select("*")
                        .eq("id", campaign_id)
                        .limit(1)
                        .execute()
                    )
                    row = (global_uuid_resp.data or [None])[0] if global_uuid_resp else None
                if row and (
                    allow_any_company
                    or str(row.get("id") or "") in assigned_ids
                    or str(row.get("sarvam_campaign_id") or "") in assigned_ids
                ):
                    return row

            if allow_any_company:
                any_resp = (
                    supabase_admin.table("outbound_campaigns")
                    .select("*")
                    .eq("sarvam_campaign_id", campaign_id)
                    .limit(1)
                    .execute()
                )
                any_row = (any_resp.data or [None])[0] if any_resp else None
                if not any_row and is_uuid:
                    any_uuid_resp = (
                        supabase_admin.table("outbound_campaigns")
                        .select("*")
                        .eq("id", campaign_id)
                        .limit(1)
                        .execute()
                    )
                    any_row = (any_uuid_resp.data or [None])[0] if any_uuid_resp else None
                if any_row:
                    return any_row
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound campaigns table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to query outbound_campaign=%s company_id=%s", campaign_id, company_id)
            raise HTTPException(status_code=500, detail="Failed to query outbound campaign.") from exc

        raise HTTPException(status_code=404, detail="Outbound campaign not found")

    async def get_campaign(
        self,
        company_id: str,
        campaign_id: str,
        *,
        allow_any_company: bool = False,
    ) -> OutboundCampaignDetail:
        """Read a single outbound campaign exclusively from Supabase."""
        row = self._find_campaign_row(company_id, campaign_id, allow_any_company=allow_any_company)
        agent_by_id, agent_by_ext = self._get_agent_maps(str(row.get("company_id") or company_id))
        return _row_to_campaign_detail(row, agent_by_id, agent_by_ext)

    async def get_campaign_agent(
        self,
        company_id: str,
        campaign_id: str,
        *,
        allow_any_company: bool = False,
    ) -> CampaignLinkedAgentResponse:
        detail = await self.get_campaign(
            company_id,
            campaign_id,
            allow_any_company=allow_any_company,
        )
        return CampaignLinkedAgentResponse(
            campaign_id=detail.campaign_id,
            external_agent_id=detail.app_id,
            is_linked=detail.is_agent_linked,
            agent=detail.linked_agent,
            external_agent_details=None,
        )

    # ------------------------------------------------------------------
    # Synchronization (Backend-only Sarvam -> Supabase)
    # ------------------------------------------------------------------
    def _load_campaign_associations_map(self, company_id: str) -> Dict[str, List[Dict[str, Any]]]:
        """Load persisted campaign associations from outbound_campaigns without swallowing DB errors."""
        try:
            camp_rows = self._fetch_all_table_rows(
                "outbound_campaigns",
                company_id,
                active_only=True,
                order_col="updated_at",
                order_desc=True,
            )
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound campaigns table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to load outbound_campaigns associations for company_id=%s", company_id)
            raise HTTPException(status_code=500, detail="Failed to load campaign associations.") from exc

        assoc_map: Dict[str, List[Dict[str, Any]]] = {}
        for cr in camp_rows:
            s_aid = cr.get("sarvam_agent_id")
            if s_aid:
                assoc_map.setdefault(str(s_aid), []).append(
                    {
                        "campaign_id": cr.get("sarvam_campaign_id"),
                        "name": cr.get("campaign_name"),
                        "status": cr.get("campaign_status"),
                    }
                )
        return assoc_map

    async def _upsert_agents(
        self,
        company_id: str,
        user_id: str,
        remote_agents: List[Dict[str, Any]],
        now_iso: str,
    ) -> Tuple[SyncEntityCounts, List[OutboundAgentRecord]]:
        try:
            existing_rows = self._fetch_all_table_rows(
                "outbound_agents",
                company_id,
                active_only=False,
                extra_eq={"provider": "sarvam"},
            )
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound agents table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to query outbound_agents during upsert for company_id=%s", company_id)
            raise HTTPException(status_code=500, detail="Failed to query outbound agents.") from exc

        existing_by_ext: Dict[str, Dict[str, Any]] = {
            str(row["external_agent_id"]): row for row in existing_rows
        }
        campaign_assocs_by_ext = self._load_campaign_associations_map(company_id)

        counts = SyncEntityCounts(fetched=len(remote_agents))
        upserted_rows: List[Dict[str, Any]] = []

        for item in remote_agents:
            ext_id = str(item.get("app_id") or item.get("id") or "").strip()
            if not ext_id:
                counts.skipped += 1
                continue

            existing = existing_by_ext.get(ext_id)
            existing_cfg = dict((existing or {}).get("agent_config") or {})
            existing_meta = dict((existing or {}).get("agent_metadata") or {})
            existing_source = (existing or {}).get("discovery_source") or existing_meta.get("source")

            disc_source = str(item.get("discovery_source") or item.get("source") or "sarvam_apps_api")
            is_auth_agent = disc_source in _AUTHORITATIVE_AGENT_SOURCES
            is_auth_deploy = disc_source in _AUTHORITATIVE_DEPLOYMENT_SOURCES

            # Preserve richer MCP name/version/status when partial REST omits or degrades them
            incoming_name = item.get("app_name") or item.get("name")
            if existing and not is_auth_agent and (not incoming_name or incoming_name == ext_id):
                ext_name = str(existing.get("external_agent_name") or ext_id)
            else:
                ext_name = str(incoming_name or ext_id)

            incoming_ver = item.get("app_version")
            existing_ver = (existing or {}).get("external_version")
            if is_auth_agent or incoming_ver is not None:
                ext_version = incoming_ver if incoming_ver is not None else existing_ver
            else:
                ext_version = existing_ver

            channel_type = str(item.get("channel_type") or (existing or {}).get("channel_type") or "v2v")

            raw_status = item.get("status")
            if raw_status is not None:
                agent_status = _normalize_agent_status(raw_status)
            elif existing and existing.get("agent_status"):
                agent_status = str(existing["agent_status"])
            else:
                agent_status = "unknown"

            # Source-aware list merging (distinguishing None vs [] vs populated)
            existing_versions = list(
                (existing or {}).get("available_versions")
                if (existing or {}).get("available_versions") is not None
                else existing_meta.get("available_versions") or []
            )
            incoming_versions = item.get("versions") if "versions" in item else item.get("available_versions")
            avail_versions = _merge_list_field(
                existing_val=existing_versions,
                incoming_val=incoming_versions,
                incoming_is_authoritative=is_auth_agent,
            )

            existing_deps = list(
                (existing or {}).get("deployment_associations")
                if (existing or {}).get("deployment_associations") is not None
                else existing_meta.get("deployment_associations") or []
            )
            incoming_deps = item.get("deployment_associations")
            dep_assocs = _merge_list_field(
                existing_val=existing_deps,
                incoming_val=incoming_deps,
                incoming_is_authoritative=is_auth_deploy,
            )

            existing_camps = list(
                (existing or {}).get("campaign_associations")
                if (existing or {}).get("campaign_associations") is not None
                else existing_meta.get("campaign_associations") or []
            )
            db_camps = campaign_assocs_by_ext.get(ext_id)
            incoming_camps = item.get("campaign_associations")
            if incoming_camps is not None:
                camp_assocs = _merge_list_field(
                    existing_val=existing_camps,
                    incoming_val=incoming_camps,
                    incoming_is_authoritative=True,
                )
            elif db_camps:
                camp_assocs = db_camps
            else:
                camp_assocs = existing_camps

            existing_deployed = bool(existing_cfg.get("is_deployed", False))
            incoming_deployed = item.get("is_deployed")
            if incoming_deployed is True:
                is_dep = True
            elif incoming_deployed is False and is_auth_deploy:
                is_dep = bool(dep_assocs)
            else:
                is_dep = existing_deployed or bool(dep_assocs)

            merged_source = _merge_discovery_source(existing_source, disc_source)
            sarvam_status = raw_status if raw_status is not None else existing_cfg.get("sarvam_status")
            classification = _derive_agent_classification(
                is_deployed=is_dep,
                deployment_associations=dep_assocs,
                campaign_associations=camp_assocs,
                available_versions=avail_versions,
                sarvam_status=sarvam_status,
            )

            incoming_cfg_fields = sanitize_provider_payload(
                {
                    k: item[k]
                    for k in (
                        "voice_config",
                        "language_config",
                        "voice",
                        "languages",
                        "variables",
                        "prompt",
                        "input_variables",
                        "output_variables",
                        "description",
                        "app_type",
                    )
                    if k in item and item[k] is not None
                }
            )
            merged_cfg = {
                **existing_cfg,
                **incoming_cfg_fields,
                "is_deployed": is_dep,
                "sarvam_status": sarvam_status,
            }

            evidence_level = "authoritative" if merged_source in _AUTHORITATIVE_AGENT_SOURCES else "partial_rest"
            merged_meta = {
                **existing_meta,
                "source": merged_source,
                "evidence_level": evidence_level,
                "is_deployed": is_dep,
                "app_type": item.get("app_type") or existing_meta.get("app_type"),
                "agent_classification": classification,
                "available_versions": avail_versions,
                "deployment_associations": dep_assocs,
                "campaign_associations": camp_assocs,
            }

            sanitized_raw = sanitize_provider_payload(dict(item.get("raw_payload") or item))
            if existing and not is_auth_agent and existing.get("raw_sarvam_response"):
                # Keep richer MCP raw payload if REST is only partial
                persisted_raw = sanitize_provider_payload(dict(existing["raw_sarvam_response"]))
            else:
                persisted_raw = sanitized_raw

            upsert_row: Dict[str, Any] = {
                "company_id": company_id,
                "provider": "sarvam",
                "external_agent_id": ext_id,
                "external_agent_name": ext_name,
                "external_version": ext_version,
                "agent_status": agent_status,
                "channel_type": channel_type,
                "agent_config": merged_cfg,
                "agent_metadata": merged_meta,
                "raw_sarvam_response": persisted_raw,
                "is_active": True,
                "last_synced_at": now_iso,
                "created_by": (existing or {}).get("created_by") or user_id,
                "agent_classification": classification,
                "available_versions": avail_versions,
                "deployment_associations": dep_assocs,
                "campaign_associations": camp_assocs,
                "discovery_source": merged_source,
            }

            try:
                table = supabase.table("outbound_agents")
                if hasattr(table, "upsert"):
                    resp = table.upsert(
                        upsert_row,
                        on_conflict="company_id,provider,external_agent_id",
                    ).execute()
                elif existing:
                    resp = (
                        table.update(upsert_row)
                        .eq("id", existing["id"])
                        .eq("company_id", company_id)
                        .execute()
                    )
                else:
                    resp = table.insert(upsert_row).execute()

                if existing:
                    counts.updated += 1
                else:
                    counts.inserted += 1
                if resp.data:
                    upserted_rows.extend(resp.data)
            except Exception as exc:
                if _is_missing_column_error(exc):
                    raise HTTPException(
                        status_code=503,
                        detail="Outbound agents inventory columns are missing. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                    ) from exc
                logger.exception("Failed to upsert outbound_agent external_agent_id=%s company_id=%s", ext_id, company_id)
                counts.failed += 1

        return counts, [_row_to_agent(r) for r in upserted_rows]

    async def import_agents(
        self,
        company_id: str,
        user_id: str,
        agents: List[AgentImportItem],
    ) -> AgentImportResponse:
        """Authoritative import of Sarvam agent inventory (e.g., from Sarvam MCP)."""
        now = datetime.now(timezone.utc)
        payloads = [a.model_dump() for a in agents]
        counts, items = await self._upsert_agents(
            company_id=company_id,
            user_id=user_id,
            remote_agents=payloads,
            now_iso=now.isoformat(),
        )

        if counts.failed > 0 and len(items) == 0:
            raise HTTPException(
                status_code=500,
                detail="Agent import failed: no agent records could be persisted.",
            )

        linked_campaigns = 0
        failed_links = 0
        ext_to_id = {a.external_agent_id: a.id for a in items}
        for ext_id, local_id in ext_to_id.items():
            try:
                res = (
                    supabase.table("outbound_campaigns")
                    .update({"outbound_agent_id": local_id})
                    .eq("company_id", company_id)
                    .eq("sarvam_agent_id", ext_id)
                    .execute()
                )
                linked_campaigns += len(res.data or [])
            except Exception as exc:
                failed_links += 1
                logger.exception(
                    "Failed to link outbound_campaigns for sarvam_agent_id=%s company_id=%s: %s",
                    ext_id,
                    company_id,
                    exc,
                )

        return AgentImportResponse(
            imported_count=len(items),
            created_count=counts.inserted,
            updated_count=counts.updated,
            skipped_count=counts.skipped,
            failed_count=counts.failed,
            linked_campaigns_count=linked_campaigns,
            failed_links_count=failed_links,
            items=items,
            synced_at=now,
        )

    async def sync_agents(self, company_id: str, user_id: str) -> AgentSyncResponse:
        """Sync Sarvam agents into public.outbound_agents."""
        try:
            remote_agents, _ = await self.sarvam.list_agents(fetch_all=True)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        now = datetime.now(timezone.utc)
        counts, items = await self._upsert_agents(
            company_id=company_id,
            user_id=user_id,
            remote_agents=remote_agents,
            now_iso=now.isoformat(),
        )
        if counts.failed > 0 and len(items) == 0:
            raise HTTPException(status_code=500, detail="Failed to persist synced agents.")

        return AgentSyncResponse(
            synced_count=len(items),
            created_count=counts.inserted,
            updated_count=counts.updated,
            items=items,
            synced_at=now,
        )

    async def sync_all(self, company_id: str, user_id: str) -> VoiceSyncResponse:
        """Fetch Sarvam campaigns & agents, upsert into Supabase, and link relationships."""
        try:
            remote_campaigns, _, _ = await self.sarvam.list_campaigns(fetch_all=True)
            remote_agents, _ = await self.sarvam.list_agents(fetch_all=True)
        except SarvamAPIError as exc:
            raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

        now = datetime.now(timezone.utc)
        now_iso = now.isoformat()

        agent_counts, _ = await self._upsert_agents(
            company_id=company_id,
            user_id=user_id,
            remote_agents=remote_agents,
            now_iso=now_iso,
        )

        _, agent_by_ext = self._get_agent_maps(company_id)

        try:
            existing_camp_rows = self._fetch_all_table_rows(
                "outbound_campaigns",
                company_id,
                active_only=False,
                extra_eq={"provider": "sarvam"},
            )
        except Exception as exc:
            if _is_missing_table_error(exc):
                raise HTTPException(
                    status_code=503,
                    detail="Outbound campaigns table is not initialized. Please run Backend/migrations/20261208_voice_outbound_agents_and_campaigns.sql on your Supabase database.",
                ) from exc
            logger.exception("Failed to query outbound_campaigns during sync for company_id=%s", company_id)
            raise HTTPException(status_code=500, detail="Failed to query outbound campaigns.") from exc

        existing_by_ext: Dict[str, Dict[str, Any]] = {
            str(row["sarvam_campaign_id"]): row for row in existing_camp_rows
        }

        camp_counts = SyncEntityCounts(fetched=len(remote_campaigns))

        for camp in remote_campaigns:
            ext_id = (camp.campaign_id or "").strip()
            if not ext_id:
                camp_counts.skipped += 1
                continue

            detail_obj = None
            try:
                detail_obj = await self.sarvam.get_campaign(ext_id)
            except SarvamAPIError as exc:
                logger.warning("Failed to fetch campaign detail for campaign_id=%s: %s", ext_id, exc)
                detail_obj = None

            cohorts: List[Dict[str, Any]] = []
            try:
                cohorts = await self.sarvam.list_campaign_cohorts(ext_id)
            except SarvamAPIError as exc:
                logger.warning("Failed to fetch campaign cohorts for campaign_id=%s: %s", ext_id, exc)
                cohorts = []

            source = detail_obj or camp
            linked_agent = agent_by_ext.get(source.app_id) if source.app_id else None
            if source.app_id and linked_agent is None:
                logger.warning(
                    "Unresolved Sarvam agent ID %s for campaign %s (company %s); preserving campaign with NULL outbound_agent_id.",
                    source.app_id,
                    ext_id,
                    company_id,
                )

            existing = existing_by_ext.get(ext_id)
            existing_meta = dict((existing or {}).get("campaign_metadata") or {})

            merged_meta: Dict[str, Any] = {
                **existing_meta,
                "app_type": source.app_type,
                "start_timestamp": source.start_timestamp,
                "end_timestamp": source.end_timestamp,
                "external_created_at": source.created_at,
                "external_updated_at": source.updated_at,
                "cohorts": sanitize_provider_payload(cohorts),
            }
            if detail_obj is not None:
                merged_meta.update(
                    {
                        "attempts_per_second": detail_obj.attempts_per_second,
                        "connection_configs": [c.model_dump() for c in detail_obj.connection_configs],
                        "retry_config": sanitize_provider_payload(detail_obj.retry_config),
                        "stats": sanitize_provider_payload(detail_obj.stats),
                        "provider_metadata": sanitize_provider_payload(detail_obj.provider_metadata),
                        "actions_available": detail_obj.actions_available,
                    }
                )

            schedule_dict = (
                source.allowed_schedule.model_dump()
                if source.allowed_schedule is not None
                else dict((existing or {}).get("schedule_config") or {})
            )
            raw_response = sanitize_provider_payload(
                detail_obj.raw_sarvam_response
                if detail_obj is not None and detail_obj.raw_sarvam_response
                else source.model_dump()
            )

            upsert_camp: Dict[str, Any] = {
                "company_id": company_id,
                "provider": "sarvam",
                "sarvam_campaign_id": ext_id,
                "campaign_name": source.name,
                "description": source.description,
                "campaign_status": source.status,
                "sarvam_agent_id": source.app_id,
                "sarvam_app_version": source.app_version,
                "outbound_agent_id": linked_agent.id if linked_agent else None,
                "timezone": schedule_dict.get("timezone"),
                "starts_at": source.start_timestamp,
                "ends_at": source.end_timestamp,
                "schedule_config": schedule_dict,
                "campaign_metadata": merged_meta,
                "raw_sarvam_response": raw_response,
                "is_active": True,
                "last_synced_at": now_iso,
                "created_by": (existing or {}).get("created_by") or user_id,
            }

            try:
                # Check if a global/canonical record already exists for this sarvam_campaign_id
                # so syncing from another sidebar company updates it instead of creating duplicates.
                global_match = None
                try:
                    gm_resp = (
                        supabase_admin.table("outbound_campaigns")
                        .select("id, company_id, is_global")
                        .eq("provider", "sarvam")
                        .eq("sarvam_campaign_id", ext_id)
                        .order("is_global", desc=True)
                        .limit(1)
                        .execute()
                    )
                    if gm_resp.data:
                        global_match = gm_resp.data[0]
                except Exception:
                    global_match = None

                if global_match and (
                    global_match.get("is_global")
                    or global_match.get("company_id") is None
                    or str(global_match.get("company_id")) != str(company_id)
                ):
                    update_payload = {k: v for k, v in upsert_camp.items() if k not in ("company_id", "created_by")}
                    supabase_admin.table("outbound_campaigns").update(update_payload).eq(
                        "id", global_match["id"]
                    ).execute()
                    camp_counts.updated += 1
                    continue

                table = supabase.table("outbound_campaigns")
                if hasattr(table, "upsert"):
                    table.upsert(
                        upsert_camp,
                        on_conflict="company_id,provider,sarvam_campaign_id",
                    ).execute()
                elif existing:
                    table.update(upsert_camp).eq("id", existing["id"]).eq("company_id", company_id).execute()
                else:
                    table.insert(upsert_camp).execute()

                if existing:
                    camp_counts.updated += 1
                else:
                    camp_counts.inserted += 1
            except Exception as exc:
                logger.exception("Failed to upsert outbound_campaign sarvam_campaign_id=%s company_id=%s", ext_id, company_id)
                camp_counts.failed += 1

        return VoiceSyncResponse(
            agents=agent_counts,
            campaigns=camp_counts,
            synced_at=now,
        )
