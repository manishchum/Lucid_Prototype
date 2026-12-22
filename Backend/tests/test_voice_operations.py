from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional
from unittest.mock import AsyncMock, MagicMock, patch
import uuid

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from services.voice.sarvam_service import SarvamService
from services.voice.schemas import OutboundCampaignDetail
from services.voice.voice_operations_service import (
    CreateOutboundCampaignRequest,
    StreamCohortRequest,
    VoiceOperationsService,
)


class _FakeResult:
    def __init__(self, data: Any):
        self.data = data


class _FakeQuery:
    def __init__(self, db: "_FakeOpsDB", table_name: str):
        self.db = db
        self.table_name = table_name
        self._op = "select"
        self._filters: List[tuple[str, Any]] = []
        self._payload: Any = None
        self._maybe_single = False
        self._single = False
        self._desc = False

    def select(self, *_args, **_kwargs):
        self._op = "select"
        return self

    def insert(self, payload: Any):
        self._op = "insert"
        self._payload = payload
        return self

    def update(self, payload: Dict[str, Any]):
        self._op = "update"
        self._payload = payload
        return self

    def upsert(self, payload: Any, on_conflict: Optional[str] = None):
        self._op = "upsert"
        self._payload = payload
        return self

    def eq(self, col: str, val: Any):
        self._filters.append((col, val))
        return self

    def order(self, _col: str, desc: bool = False):
        self._desc = desc
        return self

    def limit(self, _n: int):
        return self

    def maybe_single(self):
        self._maybe_single = True
        return self

    def single(self):
        self._single = True
        return self

    def _matches(self, row: Dict[str, Any]) -> bool:
        return all(row.get(col) == val for col, val in self._filters)

    def execute(self) -> _FakeResult:
        rows = self.db.tables.setdefault(self.table_name, [])
        now_iso = datetime.now(timezone.utc).isoformat()

        if self._op in ("insert", "upsert"):
            items = self._payload if isinstance(self._payload, list) else [self._payload]
            inserted = []
            for item in items:
                row = dict(item)
                row.setdefault("id", str(uuid.uuid4()))
                row.setdefault("created_at", now_iso)
                row.setdefault("updated_at", now_iso)
                rows.append(row)
                inserted.append(dict(row))
            return _FakeResult(inserted)

        if self._op == "update":
            updated = []
            for row in rows:
                if self._matches(row):
                    row.update(self._payload)
                    row["updated_at"] = now_iso
                    updated.append(dict(row))
            return _FakeResult(updated)

        matched = [dict(r) for r in rows if self._matches(r)]
        if self._desc:
            matched.reverse()
        if self._maybe_single:
            return _FakeResult(matched[0] if matched else None)
        if self._single:
            return _FakeResult(matched[0] if matched else {})
        return _FakeResult(matched)


class _FakeOpsDB:
    def __init__(self, initial: Optional[Dict[str, List[Dict[str, Any]]]] = None):
        self.tables: Dict[str, List[Dict[str, Any]]] = initial or {
            "outbound_agents": [],
            "outbound_campaigns": [],
            "voice_agent_sync_logs": [],
        }

    def table(self, name: str) -> _FakeQuery:
        return _FakeQuery(self, name)


def _seed_db() -> _FakeOpsDB:
    return _FakeOpsDB(
        {
            "outbound_agents": [
                {
                    "id": "agent-sarvam-1",
                    "company_id": "comp-1",
                    "provider": "sarvam",
                    "external_agent_id": "sarvam-app-123",
                    "external_agent_name": "Onboarding Coach",
                    "agent_status": "active",
                    "is_active": True,
                    "agent_config": {"app_version": 2},
                    "created_by": "user-1",
                }
            ],
            "outbound_campaigns": [],
            "voice_agent_sync_logs": [],
        }
    )


def test_sarvam_service_outbound_and_analytics_rest_methods():
    async def _run():
        sarvam = SarvamService(api_key="test-key", base_url="https://api.sarvam.ai")

        with patch.object(sarvam, "_request_json", new_callable=AsyncMock) as mock_json:
            mock_json.return_value = {
                "campaign_id": "camp-99",
                "name": "Q1 Checkin",
                "status": "draft",
                "start_timestamp": "2026-12-10T09:00:00Z",
                "end_timestamp": "2026-12-11T09:00:00Z",
                "allowed_schedule": {"timezone": "Asia/Kolkata"},
                "app_config": {"app_id": "app-1", "app_version": 2, "attempts_per_second": 0.5, "connection_configs": []},
            }
            camp_detail = await sarvam.create_campaign({"name": "Q1 Checkin"})
            assert camp_detail.campaign_id == "camp-99"

            mock_json.return_value = {"cohort_id": "coh-1", "count": 1}
            coh_res = await sarvam.stream_cohort_users(
                campaign_id="camp-99",
                name="Batch A",
                users=[{"phone_number": "+919876543210"}],
            )
            assert coh_res["cohort_id"] == "coh-1"

            mock_json.return_value = {"interactions": [{"id": "int-1"}]}
            ints = await sarvam.list_interactions(app_id="app-1")
            assert ints["interactions"][0]["id"] == "int-1"

            mock_json.return_value = {"transcript": [{"speaker": "agent", "text": "Hello"}]}
            tr = await sarvam.get_interaction_transcript(app_id="app-1", interaction_id="int-1")
            assert tr["transcript"][0]["text"] == "Hello"

        mock_resp_ok = MagicMock(status_code=200, content=b"RIFF....WAVE", text="")
        mock_resp_404 = MagicMock(status_code=404, content=b"", text="Not found")
        mock_client = AsyncMock()
        mock_client.__aenter__ = AsyncMock(return_value=mock_client)
        mock_client.__aexit__ = AsyncMock(return_value=False)
        mock_client.get = AsyncMock(side_effect=[mock_resp_ok, mock_resp_404])

        with patch("services.voice.sarvam_service.httpx.AsyncClient", return_value=mock_client):
            audio = await sarvam.get_interaction_recording(app_id="app-1", interaction_id="int-1")
            assert audio == b"RIFF....WAVE"
            missing = await sarvam.get_interaction_recording(app_id="app-1", interaction_id="int-missing")
            assert missing is None

    asyncio.run(_run())


def test_operations_create_campaign_and_stream_cohort():
    async def _run():
        fake_db = _seed_db()
        sarvam = SarvamService(api_key="test-key")
        ops = VoiceOperationsService(sarvam_service=sarvam)

        with pytest.raises(ValidationError):
            StreamCohortRequest(name="Bad", users=[{"phone_number": "9876543210"}])

        with (
            patch("services.voice.voice_operations_service.supabase", fake_db),
            patch("services.voice.voice_service.supabase", fake_db),
            patch.object(sarvam, "create_campaign", new_callable=AsyncMock) as mock_camp,
            patch.object(sarvam, "stream_cohort_users", new_callable=AsyncMock) as mock_stream,
        ):
            camp_req_unconfirmed = CreateOutboundCampaignRequest(
                name="Safety Check",
                app_version=2,
                start_timestamp="2026-12-10T09:00:00Z",
                end_timestamp="2026-12-11T09:00:00Z",
                allowed_schedule={"timezone": "Asia/Kolkata"},
                connection_configs=[{"provider": "plivo"}],
                confirm_launch=False,
            )
            with pytest.raises(HTTPException) as exc_info:
                await ops.create_outbound_campaign(
                    company_id="comp-1",
                    user_id="user-1",
                    agent_id="agent-sarvam-1",
                    req=camp_req_unconfirmed,
                )
            assert exc_info.value.status_code == 400
            mock_camp.assert_not_awaited()

            mock_camp.return_value = OutboundCampaignDetail(
                campaign_id="camp-sarvam-77",
                name="Onboarding Wave 1",
                status="active",
                start_timestamp="2026-12-10T09:00:00Z",
                end_timestamp="2026-12-11T09:00:00Z",
                allowed_schedule=None,
                raw_sarvam_response={"campaign_id": "camp-sarvam-77"},
            )
            camp_req = CreateOutboundCampaignRequest(
                name="Onboarding Wave 1",
                app_version=2,
                start_timestamp="2026-12-10T09:00:00Z",
                end_timestamp="2026-12-11T09:00:00Z",
                allowed_schedule={"timezone": "Asia/Kolkata"},
                connection_configs=[{"provider": "plivo"}],
                confirm_launch=True,
            )
            created = await ops.create_outbound_campaign(
                company_id="comp-1",
                user_id="user-1",
                agent_id="agent-sarvam-1",
                req=camp_req,
            )
            assert created["campaign"].campaign_id == "camp-sarvam-77"
            assert len(fake_db.tables["outbound_campaigns"]) == 1

            mock_stream.return_value = {"cohort_id": "coh-77", "queued": 1}
            streamed = await ops.stream_cohort_to_campaign(
                company_id="comp-1",
                user_id="user-1",
                campaign_id="camp-sarvam-77",
                req=StreamCohortRequest(name="Wave 1", users=[{"phone_number": "+919876543210"}]),
            )
            assert streamed["cohort_id"] == "coh-77"

    asyncio.run(_run())
