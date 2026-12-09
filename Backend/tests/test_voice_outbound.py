import asyncio
import os
import sys
from typing import Any, Dict, List
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi import HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.voice.sarvam_service import (
    SarvamAuthError,
    SarvamConfigError,
    SarvamRateLimitError,
    SarvamService,
    SarvamTimeoutError,
)
from services.voice.schemas import OutboundCampaignDetail, OutboundCampaignSummary
from services.voice.voice_service import VoiceService


def _make_mock_response(status_code: int, json_body: Dict[str, Any]) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status_code
    resp.json.return_value = json_body
    return resp


def test_sarvam_list_campaigns_with_pagination():
    async def _run():
        svc = SarvamService(api_key="k", org_id="org1", workspace_id="ws1", max_retries=0)
        page1 = _make_mock_response(
            200,
            {
                "items": [
                    {
                        "campaign_id": "camp-1",
                        "name": "Camp One",
                        "status": "active",
                        "app_id": "app-1",
                        "app_version": 2,
                    }
                ],
                "total": 2,
                "limit": 1,
                "offset": 0,
                "next_page_uri": "/next",
            },
        )
        page2 = _make_mock_response(
            200,
            {
                "items": [
                    {
                        "campaign_id": "camp-2",
                        "name": "Camp Two",
                        "status": "paused",
                        "app_id": "app-2",
                        "app_version": 1,
                    }
                ],
                "total": 2,
                "limit": 1,
                "offset": 1,
                "next_page_uri": None,
            },
        )

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.request.side_effect = [page1, page2]

        with patch("services.voice.sarvam_service.httpx.AsyncClient", return_value=mock_client):
            items, total, more = await svc.list_campaigns(fetch_all=True)

        assert total == 2
        assert more is False
        assert [c.campaign_id for c in items] == ["camp-1", "camp-2"]

    asyncio.run(_run())


def test_sarvam_get_campaign_detail_and_masking():
    async def _run():
        svc = SarvamService(api_key="k", org_id="org1", workspace_id="ws1", max_retries=0)
        resp = _make_mock_response(
            200,
            {
                "campaign_id": "camp-1",
                "name": "Camp One",
                "status": "active",
                "app_config": {
                    "app_id": "app-1",
                    "app_version": 3,
                    "attempts_per_second": 1.5,
                    "connection_configs": [
                        {"connection_id": "conn-1", "phone_numbers": ["+919876543210"], "weight": 1}
                    ],
                    "retry_config": {"max_retries": 2},
                },
                "allowed_schedule": {
                    "timezone": "Asia/Kolkata",
                    "allowed_start_time": "09:00",
                    "allowed_end_time": "18:00",
                    "allowed_days": ["Monday"],
                },
            },
        )
        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.request.return_value = resp

        with patch("services.voice.sarvam_service.httpx.AsyncClient", return_value=mock_client):
            detail = await svc.get_campaign("camp-1")

        assert detail.app_id == "app-1"
        assert detail.attempts_per_second == 1.5
        assert detail.connection_configs[0].masked_phone_numbers == ["*********3210"]

    asyncio.run(_run())


def test_sarvam_error_handling_auth_ratelimit_timeout_config():
    async def _run():
        unconfigured = SarvamService(api_key="", org_id="", workspace_id="")
        with pytest.raises(SarvamConfigError):
            await unconfigured.list_campaigns()

        svc = SarvamService(api_key="bad", org_id="org1", workspace_id="ws1", max_retries=1)

        mock_auth = AsyncMock()
        mock_auth.__aenter__.return_value = mock_auth
        mock_auth.request.return_value = _make_mock_response(401, {})
        with patch("services.voice.sarvam_service.httpx.AsyncClient", return_value=mock_auth):
            with pytest.raises(SarvamAuthError):
                await svc.list_campaigns()

        mock_rl = AsyncMock()
        mock_rl.__aenter__.return_value = mock_rl
        mock_rl.request.return_value = _make_mock_response(429, {})
        with (
            patch("services.voice.sarvam_service.httpx.AsyncClient", return_value=mock_rl),
            patch("services.voice.sarvam_service.asyncio.sleep", new_callable=AsyncMock),
        ):
            with pytest.raises(SarvamRateLimitError):
                await svc.list_campaigns()

        mock_to = AsyncMock()
        mock_to.__aenter__.return_value = mock_to
        mock_to.request.side_effect = httpx.ReadTimeout("timed out")
        with (
            patch("services.voice.sarvam_service.httpx.AsyncClient", return_value=mock_to),
            patch("services.voice.sarvam_service.asyncio.sleep", new_callable=AsyncMock),
        ):
            with pytest.raises(SarvamTimeoutError):
                await svc.list_campaigns()

    asyncio.run(_run())


class _FakeTableQuery:
    def __init__(self, table_name: str, store: List[Dict[str, Any]]):
        self._table_name = table_name
        self._store = store
        self._filters: List[Any] = []
        self._op = "select"
        self._payload: Any = None
        self._single = False

    def select(self, *_args):
        self._op = "select"
        return self

    def insert(self, payload: Dict[str, Any]):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload: Dict[str, Any]):
        self._op = "update"
        self._payload = payload
        return self

    def eq(self, col: str, val: Any):
        self._filters.append((col, val))
        return self

    def order(self, *_args, **_kwargs):
        return self

    def range(self, start: int, end: int):
        self._range = (start, end)
        return self

    def upsert(self, payload: Dict[str, Any], on_conflict: str = ""):
        self._op = "upsert"
        self._payload = payload
        self._on_conflict = [c.strip() for c in on_conflict.split(",") if c.strip()]
        return self

    def maybe_single(self):
        self._single = True
        return self

    def execute(self):
        res = MagicMock()
        if self._op == "insert":
            prefix = "agent" if self._table_name == "outbound_agents" else "camp"
            row = {
                "id": f"{prefix}-uuid-{len(self._store) + 1}",
                **self._payload,
            }
            self._store.append(row)
            res.data = [row]
            return res

        if self._op == "upsert":
            conflict_cols = getattr(self, "_on_conflict", [])
            existing = next(
                (
                    r
                    for r in self._store
                    if conflict_cols and all(r.get(c) == self._payload.get(c) for c in conflict_cols)
                ),
                None,
            )
            if existing is not None:
                existing.update(self._payload)
                res.data = [existing]
            else:
                prefix = "agent" if self._table_name == "outbound_agents" else "camp"
                row = {
                    "id": f"{prefix}-uuid-{len(self._store) + 1}",
                    **self._payload,
                }
                self._store.append(row)
                res.data = [row]
            return res

        matched = [
            r for r in self._store if all(r.get(col) == val for col, val in self._filters)
        ]
        if self._op == "update":
            for r in matched:
                r.update(self._payload)
            res.data = matched
            return res

        if hasattr(self, "_range"):
            start, end = self._range
            matched = matched[start : end + 1]

        if self._single:
            res.data = matched[0] if matched else None
        else:
            res.data = matched
        return res


class _FakeSupabase:
    def __init__(
        self,
        agents: List[Dict[str, Any]] | None = None,
        campaigns: List[Dict[str, Any]] | None = None,
    ):
        self.tables: Dict[str, List[Dict[str, Any]]] = {
            "outbound_agents": list(agents or []),
            "outbound_campaigns": list(campaigns or []),
        }

    def table(self, name: str):
        assert name in self.tables
        return _FakeTableQuery(name, self.tables[name])


def test_get_campaigns_and_agents_never_call_sarvam():
    async def _run():
        fake_db = _FakeSupabase(
            agents=[
                {
                    "id": "agent-1",
                    "company_id": "comp-1",
                    "provider": "sarvam",
                    "external_agent_id": "app-1",
                    "external_agent_name": "Atbiz Lobby",
                    "external_version": 36,
                    "agent_status": "active",
                    "channel_type": "v2v",
                    "agent_config": {},
                    "is_active": True,
                }
            ],
            campaigns=[
                {
                    "id": "camp-row-1",
                    "company_id": "comp-1",
                    "provider": "sarvam",
                    "sarvam_campaign_id": "test-atbiz-1",
                    "campaign_name": "test-atbiz",
                    "campaign_status": "active",
                    "sarvam_agent_id": "app-1",
                    "sarvam_app_version": 36,
                    "outbound_agent_id": "agent-1",
                    "schedule_config": {},
                    "campaign_metadata": {},
                    "is_active": True,
                }
            ],
        )

        mock_sarvam = MagicMock()
        mock_sarvam.list_campaigns = AsyncMock(side_effect=AssertionError("GET must not call Sarvam"))
        mock_sarvam.list_agents = AsyncMock(side_effect=AssertionError("GET must not call Sarvam"))
        mock_sarvam.get_campaign = AsyncMock(side_effect=AssertionError("GET must not call Sarvam"))

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService(sarvam_service=mock_sarvam)
            agents = vs.list_agents("comp-1")
            camps = await vs.list_campaigns("comp-1")
            detail = await vs.get_campaign("comp-1", "test-atbiz-1")

        assert agents.total == 1
        assert camps.total == 1
        assert camps.items[0].is_agent_linked is True
        assert camps.items[0].linked_agent.id == "agent-1"
        assert detail.campaign_id == "test-atbiz-1"

    asyncio.run(_run())


def test_sync_all_persists_8_campaigns_3_agents_idempotently():
    async def _run():
        fake_db = _FakeSupabase()
        remote_campaigns = [
            OutboundCampaignSummary(
                campaign_id=f"camp-{i}",
                name=f"Campaign {i}",
                status="active" if i == 1 else "ended",
                app_id=f"app-{(i % 3) + 1}",
                app_version=10 + i,
            )
            for i in range(1, 9)
        ]
        remote_agents = [
            {"app_id": f"app-{j}", "app_name": f"Agent {j}", "app_version": 10 + j, "status": "active"}
            for j in range(1, 4)
        ]

        mock_sarvam = MagicMock()
        mock_sarvam.list_campaigns = AsyncMock(return_value=(remote_campaigns, 8, False))
        mock_sarvam.list_agents = AsyncMock(return_value=(remote_agents, 3))
        mock_sarvam.list_campaign_cohorts = AsyncMock(
            return_value=[{"cohort_id": "coh-1", "name": "Cohort 1", "status": "completed"}]
        )
        mock_sarvam.get_campaign = AsyncMock(
            side_effect=lambda cid: OutboundCampaignDetail(
                campaign_id=cid,
                name=f"Campaign {cid}",
                status="active" if cid == "camp-1" else "ended",
                app_id=next(c.app_id for c in remote_campaigns if c.campaign_id == cid),
                app_version=10,
                raw_sarvam_response={"campaign_id": cid, "status": "active" if cid == "camp-1" else "ended"},
                provider_metadata={"experiment_id": None},
            )
        )

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService(sarvam_service=mock_sarvam)
            res1 = await vs.sync_all(company_id="comp-1", user_id="user-1")
            # Second sync must update, never duplicate
            res2 = await vs.sync_all(company_id="comp-1", user_id="user-1")

        assert res1.agents.inserted == 3
        assert res1.campaigns.inserted == 8
        assert res2.agents.inserted == 0
        assert res2.agents.updated == 3
        assert res2.campaigns.inserted == 0
        assert res2.campaigns.updated == 8
        assert len(fake_db.tables["outbound_agents"]) == 3
        assert len(fake_db.tables["outbound_campaigns"]) == 8
        assert all(c["outbound_agent_id"] is not None for c in fake_db.tables["outbound_campaigns"])
        assert all(c["raw_sarvam_response"] for c in fake_db.tables["outbound_campaigns"])
        assert all(c["campaign_metadata"]["cohorts"] for c in fake_db.tables["outbound_campaigns"])
        assert all(a["raw_sarvam_response"] for a in fake_db.tables["outbound_agents"])
        assert all(a["agent_metadata"] for a in fake_db.tables["outbound_agents"])

    asyncio.run(_run())


def test_sync_preserves_campaign_when_agent_unresolved():
    async def _run():
        fake_db = _FakeSupabase()
        mock_sarvam = MagicMock()
        mock_sarvam.list_campaigns = AsyncMock(
            return_value=(
                [
                    OutboundCampaignSummary(
                        campaign_id="camp-orphan",
                        name="Orphan Campaign",
                        status="active",
                        app_id="missing-app-id",
                    )
                ],
                1,
                False,
            )
        )
        mock_sarvam.list_agents = AsyncMock(return_value=([], 0))
        mock_sarvam.list_campaign_cohorts = AsyncMock(return_value=[])
        mock_sarvam.get_campaign = AsyncMock(
            return_value=OutboundCampaignDetail(
                campaign_id="camp-orphan",
                name="Orphan Campaign",
                status="active",
                app_id="missing-app-id",
                raw_sarvam_response={"campaign_id": "camp-orphan"},
            )
        )

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService(sarvam_service=mock_sarvam)
            res = await vs.sync_all(company_id="comp-1", user_id="user-1")

        assert res.campaigns.inserted == 1
        assert len(fake_db.tables["outbound_campaigns"]) == 1
        assert fake_db.tables["outbound_campaigns"][0]["outbound_agent_id"] is None
        assert fake_db.tables["outbound_campaigns"][0]["sarvam_agent_id"] == "missing-app-id"

    asyncio.run(_run())


def test_dashboard_refresh_serves_synced_records_when_sarvam_unavailable():
    """Scenario:
    1. Sync all agents and campaigns from Sarvam.
    2. Make Sarvam unavailable (timeout / 503).
    3. Refresh dashboard (GET campaigns, GET agents, GET campaign detail).
    4. Confirm all previously synchronized records still appear from Supabase.
    """
    async def _run():
        fake_db = _FakeSupabase()
        remote_campaigns = [
            OutboundCampaignSummary(
                campaign_id=f"camp-{i}",
                name=f"Campaign {i}",
                status="active" if i == 1 else "paused" if i == 2 else "ended",
                app_id=f"app-{(i % 3) + 1}",
                app_version=5,
            )
            for i in range(1, 9)
        ]
        remote_agents = [
            {"app_id": f"app-{j}", "app_name": f"Agent {j}", "app_version": 5, "status": "active"}
            for j in range(1, 4)
        ]

        mock_sarvam = MagicMock()
        mock_sarvam.list_campaigns = AsyncMock(return_value=(remote_campaigns, 8, False))
        mock_sarvam.list_agents = AsyncMock(return_value=(remote_agents, 3))
        mock_sarvam.list_campaign_cohorts = AsyncMock(return_value=[])
        mock_sarvam.get_campaign = AsyncMock(
            side_effect=lambda cid: OutboundCampaignDetail(
                campaign_id=cid,
                name=f"Campaign {cid}",
                status="active" if cid == "camp-1" else "paused" if cid == "camp-2" else "ended",
                app_id=next(c.app_id for c in remote_campaigns if c.campaign_id == cid),
                app_version=5,
                raw_sarvam_response={"campaign_id": cid},
            )
        )

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService(sarvam_service=mock_sarvam)

            # 1. Successful sync
            sync_res = await vs.sync_all(company_id="comp-1", user_id="user-1")
            assert sync_res.agents.inserted == 3
            assert sync_res.campaigns.inserted == 8

            # 2. Make Sarvam completely unavailable
            mock_sarvam.list_campaigns = AsyncMock(side_effect=SarvamTimeoutError("Sarvam unreachable"))
            mock_sarvam.list_agents = AsyncMock(side_effect=SarvamTimeoutError("Sarvam unreachable"))
            mock_sarvam.get_campaign = AsyncMock(side_effect=SarvamTimeoutError("Sarvam unreachable"))

            # 3. Refresh dashboard (DB-backed GETs only)
            refreshed_campaigns = await vs.list_campaigns(company_id="comp-1")
            refreshed_agents = vs.list_agents(company_id="comp-1")
            refreshed_detail = await vs.get_campaign(company_id="comp-1", campaign_id="camp-1")

            # 4. Confirm all synced records still appear
            assert refreshed_campaigns.total == 8
            assert refreshed_campaigns.summary.total_campaigns == 8
            assert refreshed_campaigns.summary.active_campaigns == 1
            assert refreshed_campaigns.summary.paused_campaigns == 1
            assert refreshed_campaigns.summary.total_agents == 3
            assert all(c.is_agent_linked for c in refreshed_campaigns.items)
            assert refreshed_agents.total == 3
            assert refreshed_detail.campaign_id == "camp-1"
            assert refreshed_detail.is_agent_linked is True

    asyncio.run(_run())


def test_import_agents_preserves_testing_only_and_classifies():
    async def _run():
        from services.voice.schemas import AgentImportItem

        fake_db = _FakeSupabase(
            campaigns=[
                {
                    "id": "camp-row-1",
                    "company_id": "comp-1",
                    "provider": "sarvam",
                    "sarvam_campaign_id": "camp-1",
                    "campaign_name": "Campaign 1",
                    "campaign_status": "active",
                    "sarvam_agent_id": "app-camp",
                    "outbound_agent_id": None,
                    "is_active": True,
                }
            ]
        )

        items = [
            AgentImportItem(
                app_id="app-test-only",
                app_name="Testing Only Draft",
                app_version=2,
                status="draft",
                is_deployed=False,
                versions=[{"app_version": 2, "status": "draft"}],
            ),
            AgentImportItem(
                app_id="app-committed",
                app_name="Committed Agent",
                app_version=4,
                status="draft",
                is_deployed=False,
                versions=[{"app_version": 3, "status": "committed"}, {"app_version": 4, "status": "draft"}],
            ),
            AgentImportItem(
                app_id="app-camp",
                app_name="Campaign Agent",
                app_version=36,
                status="draft",
                is_deployed=False,
            ),
        ]

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService()
            res = await vs.import_agents(company_id="comp-1", user_id="user-1", agents=items)
            all_agents = vs.list_agents("comp-1")
            drafts = vs.list_agents("comp-1", classification="draft_testing")

        assert res.imported_count == 3
        assert res.created_count == 3
        assert res.linked_campaigns_count == 1
        assert all_agents.counts_by_classification["draft_testing"] == 1
        assert all_agents.counts_by_classification["committed"] == 1
        assert all_agents.counts_by_classification["campaign_associated"] == 1
        assert drafts.total == 1
        assert drafts.items[0].external_agent_id == "app-test-only"

    asyncio.run(_run())


def test_classification_precedence_and_no_active_deployment_inference():
    from services.voice.voice_service import _derive_agent_classification, _normalize_agent_status

    # 1. Campaign + deployed -> campaign_associated
    assert (
        _derive_agent_classification(
            is_deployed=True,
            deployment_associations=[{"deployment_id": "d1"}],
            campaign_associations=[{"campaign_id": "c1"}],
            available_versions=[{"app_version": 1, "status": "committed"}],
            sarvam_status="active",
        )
        == "campaign_associated"
    )
    # 2. Deployed without campaign -> deployed
    assert (
        _derive_agent_classification(
            is_deployed=True,
            deployment_associations=[],
            campaign_associations=[],
            available_versions=[{"app_version": 1, "status": "committed"}],
            sarvam_status="active",
        )
        == "deployed"
    )
    # 3. Committed without deployment or campaign -> committed
    assert (
        _derive_agent_classification(
            is_deployed=False,
            deployment_associations=[],
            campaign_associations=[],
            available_versions=[{"app_version": 1, "status": "committed"}],
            sarvam_status="draft",
        )
        == "committed"
    )
    # 4. Generic 'active' status must NOT infer deployed
    assert (
        _derive_agent_classification(
            is_deployed=False,
            deployment_associations=[],
            campaign_associations=[],
            available_versions=[],
            sarvam_status="active",
        )
        == "draft_testing"
    )
    # 5. Unknown / missing status preserved as 'unknown'
    assert _normalize_agent_status(None) == "unknown"
    assert _normalize_agent_status("") == "unknown"
    assert _normalize_agent_status("weird_provider_state") == "unknown"
    assert _normalize_agent_status("draft") == "draft"


def test_source_aware_merging_protects_mcp_inventory_from_rest_sync():
    async def _run():
        from services.voice.schemas import AgentImportItem

        fake_db = _FakeSupabase()
        mcp_item = AgentImportItem(
            app_id="app-rich",
            app_name="Rich MCP Agent",
            app_version=5,
            status="draft",
            is_deployed=True,
            versions=[{"app_version": 4, "status": "committed"}, {"app_version": 5, "status": "draft"}],
            deployment_associations=[{"deployment_id": "dep-1", "name": "Inbound Line"}],
            campaign_associations=[],
            voice={"internal_id": "v-1"},
            languages={"initial_language_name": "Hindi"},
            variables={"user_name": {"type": "string"}},
            discovery_source="sarvam_mcp",
            raw_payload={"app_id": "app-rich", "api_key": "secret-123"},
        )

        # Subsequent partial REST sync (e.g., campaign-derived)
        mock_sarvam = MagicMock()
        mock_sarvam.list_agents = AsyncMock(
            return_value=(
                [
                    {
                        "app_id": "app-rich",
                        "app_name": "app-rich",
                        "app_version": None,
                        "status": None,
                        "is_deployed": None,
                        "versions": None,
                        "deployment_associations": None,
                        "campaign_associations": [{"campaign_id": "camp-1", "name": "Camp 1"}],
                        "source": "derived_from_campaigns",
                    }
                ],
                1,
            )
        )

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService(sarvam_service=mock_sarvam)
            await vs.import_agents(company_id="comp-1", user_id="admin-1", agents=[mcp_item])
            await vs.sync_agents(company_id="comp-1", user_id="admin-1")
            stored = vs.list_agents("comp-1").items[0]

        assert stored.external_agent_name == "Rich MCP Agent"
        assert stored.external_version == 5
        assert stored.discovery_source == "sarvam_mcp"
        assert len(stored.available_versions) == 2
        assert len(stored.deployment_associations) == 1
        assert len(stored.campaign_associations) == 1
        assert stored.agent_config["voice"] == {"internal_id": "v-1"}
        assert stored.agent_config["is_deployed"] is True
        assert stored.agent_classification == "campaign_associated"
        assert fake_db.tables["outbound_agents"][0]["raw_sarvam_response"]["api_key"] == "[REDACTED]"

    asyncio.run(_run())


def test_sanitizer_redacts_secrets_and_preserves_legit_config():
    from services.voice.sanitizer import sanitize_provider_payload

    payload = {
        "api_key": "sk-1234567890abcdef123456",
        "headers": {"Authorization": "Bearer secret-jwt-token"},
        "webhook_config": {"signing_secret": "whsec_abc", "webhook_id": "wh-1"},
        "voice_config": {"internal_id": "v-1", "pace": 1.1},
        "max_tokens": 2048,
        "phone_numbers": ["+919876543210"],
    }
    cleaned = sanitize_provider_payload(payload)
    assert cleaned["api_key"] == "[REDACTED]"
    assert cleaned["headers"]["Authorization"] == "[REDACTED]"
    assert cleaned["webhook_config"]["signing_secret"] == "[REDACTED]"
    assert cleaned["webhook_config"]["webhook_id"] == "wh-1"
    assert cleaned["voice_config"] == {"internal_id": "v-1", "pace": 1.1}
    assert cleaned["max_tokens"] == 2048
    assert cleaned["phone_numbers"] == ["*********3210"]


def test_import_schema_validation_and_missing_extended_columns_error():
    from pydantic import ValidationError
    from services.voice.schemas import AgentImportItem, AgentImportRequest

    with pytest.raises(ValidationError):
        AgentImportItem(app_id="   ", app_name="Valid")

    with pytest.raises(ValidationError):
        AgentImportRequest(
            agents=[
                AgentImportItem(app_id="dup-1", app_name="One"),
                AgentImportItem(app_id="dup-1", app_name="Two"),
            ]
        )

    async def _run():
        class _MissingColTable(_FakeTableQuery):
            def upsert(self, *_args, **_kwargs):
                raise Exception("PGRST204: Could not find the 'agent_classification' column")

        class _MissingColDB(_FakeSupabase):
            def table(self, name: str):
                if name == "outbound_agents" and getattr(self, "_fail_upsert", False):
                    return _MissingColTable(name, self.tables[name])
                return super().table(name)

        db = _MissingColDB()
        db._fail_upsert = True
        with patch("services.voice.voice_service.supabase", db):
            vs = VoiceService()
            with pytest.raises(HTTPException) as exc:
                await vs.import_agents(
                    company_id="comp-1",
                    user_id="admin-1",
                    agents=[AgentImportItem(app_id="a1", app_name="Agent 1")],
                )
            assert exc.value.status_code == 503
            assert "20261208_voice_outbound_agents_and_campaigns.sql" in exc.value.detail

    asyncio.run(_run())


def test_admin_authorization_rejects_non_admin_and_cross_company():
    async def _run():
        from starlette.requests import Request
        from utils.auth import RequestAuth, require_company_admin

        req = Request({"type": "http", "path": "/api/voice/agents/import", "headers": []})
        auth_ctx = RequestAuth(user_id="user-1", company_id="comp-1", email="u@example.com", source="jwt")

        # Non-admin rejected
        with patch("utils.db.permissions.check_user_permission", AsyncMock(return_value=False)):
            with pytest.raises(HTTPException) as exc:
                await require_company_admin(
                    request=req,
                    x_company_id=None,
                    auth_ctx=auth_ctx,
                    company_id="comp-1",
                )
            assert exc.value.status_code == 403

        # Cross-company override by non-developer rejected
        with patch("utils.db.permissions.check_user_permission", AsyncMock(return_value=False)):
            with pytest.raises(HTTPException) as exc2:
                await require_company_admin(
                    request=req,
                    x_company_id="comp-other",
                    auth_ctx=auth_ctx,
                    company_id="comp-1",
                )
            assert exc2.value.status_code == 403

    asyncio.run(_run())


def test_db_pagination_retrieves_multiple_pages():
    fake_db = _FakeSupabase(
        agents=[
            {
                "id": f"ag-{i}",
                "company_id": "comp-1",
                "provider": "sarvam",
                "external_agent_id": f"app-{i}",
                "external_agent_name": f"Agent {i:03d}",
                "is_active": True,
            }
            for i in range(605)
        ]
    )
    with patch("services.voice.voice_service.supabase", fake_db):
        vs = VoiceService()
        page1 = vs.list_agents("comp-1", offset=0, limit=100)
        page2 = vs.list_agents("comp-1", offset=600, limit=100)

    assert page1.total == 605
    assert len(page1.items) == 100
    assert page1.more is True
    assert len(page2.items) == 5
    assert page2.more is False


def test_failed_sarvam_sync_preserves_existing_records_and_tenant_isolation():
    async def _run():
        fake_db = _FakeSupabase(
            agents=[
                {
                    "id": "agent-comp-2",
                    "company_id": "comp-2",
                    "provider": "sarvam",
                    "external_agent_id": "app-1",
                    "external_agent_name": "Tenant 2 Agent",
                    "is_active": True,
                }
            ],
            campaigns=[
                {
                    "id": "camp-comp-1",
                    "company_id": "comp-1",
                    "provider": "sarvam",
                    "sarvam_campaign_id": "camp-existing",
                    "campaign_name": "Existing",
                    "campaign_status": "active",
                    "is_active": True,
                }
            ],
        )

        mock_sarvam = MagicMock()
        mock_sarvam.list_campaigns = AsyncMock(side_effect=SarvamTimeoutError("Sarvam down"))

        with patch("services.voice.voice_service.supabase", fake_db):
            vs = VoiceService(sarvam_service=mock_sarvam)
            with pytest.raises(HTTPException) as exc:
                await vs.sync_all(company_id="comp-1", user_id="user-1")
            assert exc.value.status_code == 504

            # Existing campaign must remain intact
            assert len(fake_db.tables["outbound_campaigns"]) == 1
            # Tenant isolation: comp-1 cannot see comp-2's agent
            with pytest.raises(HTTPException) as exc2:
                vs.get_agent(company_id="comp-1", agent_id="agent-comp-2")
            assert exc2.value.status_code == 404

    asyncio.run(_run())
