"""Tests for podcast/video session ingestion and the Mixpanel event mapping."""
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.content_events_service import build_session_row, normalize_language
from services.mixpanel_forwarder import build_mixpanel_event

SID = "sess-12345678"
PM = str(uuid.uuid4())


def _ev(**kw):
    base = dict(
        session_id=SID, processed_module_id=PM, content_type="podcast", surface="mobile",
        language="en", watched_seconds=60, content_duration_seconds=600,
        max_position_seconds=60, reached_end=False,
    )
    base.update(kw)
    return base


def test_normalize_language():
    assert normalize_language("Hinglish") == ("hinglish", None)
    assert normalize_language("English") == ("en", None)
    assert normalize_language(None) == ("en", None)
    assert normalize_language("klingon") == ("other", "klingon")


def test_watched_capped_to_1_5x_duration():
    row = build_session_row(_ev(watched_seconds=5000))
    assert row["watched_seconds"] == 900
    assert row["metadata"]["watched_capped"] is True
    assert row["metadata"]["raw_watched_seconds"] == 5000


def test_completion_threshold_and_reached_end():
    assert build_session_row(_ev(watched_seconds=539))["completed"] is False
    assert build_session_row(_ev(watched_seconds=540))["completed"] is True
    done = build_session_row(_ev(watched_seconds=10, reached_end=True))
    assert done["completed"] is True and done["progress_pct"] == 100.0


def test_late_flush_never_shrinks_session():
    first = build_session_row(_ev(watched_seconds=300, max_position_seconds=300))
    merged = build_session_row(_ev(watched_seconds=100, max_position_seconds=100), existing=first)
    assert merged["watched_seconds"] == 300
    assert merged["max_position_seconds"] == 300
    assert merged["started_at"] == first["started_at"]


def test_completed_is_sticky():
    first = build_session_row(_ev(reached_end=True))
    again = build_session_row(_ev(watched_seconds=1), existing=first)
    assert again["completed"] is True


def test_unknown_duration_does_not_divide_by_zero():
    row = build_session_row(_ev(content_duration_seconds=0, watched_seconds=30))
    assert row["progress_pct"] == 0.0 and row["completed"] is False


def test_bad_client_clock_is_replaced():
    now = datetime.now(timezone.utc)
    future = build_session_row(_ev(started_at=now + timedelta(days=2)), now=now)
    old = build_session_row(_ev(started_at=now - timedelta(days=30)), now=now)
    assert future["started_at"] == now.isoformat()
    assert old["started_at"] == now.isoformat()


def test_unknown_language_goes_to_other_with_raw_in_metadata():
    row = build_session_row(_ev(language="Pirate"))
    assert row["language"] == "other" and row["metadata"]["raw_language"] == "pirate"


def test_mixpanel_event_mapping_ist_and_no_pii():
    # 20:00 UTC Monday == 01:30 IST Tuesday
    started = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)
    row = {
        "user_id": str(uuid.uuid4()), "session_id": SID, "company_id": str(uuid.uuid4()),
        "processed_module_id": PM, "training_module_id": None, "module_title": "Intro",
        "content_type": "video", "language": "hinglish", "surface": "web", "app_version": None,
        "watched_seconds": 120, "content_duration_seconds": 300, "progress_pct": 40,
        "completed": False, "started_at": started.isoformat(),
    }
    ev = build_mixpanel_event(row, "tok", {"function": "Sales", "sub_function": None})
    p = ev["properties"]
    assert ev["event"] == "content_session"
    assert p["hour_ist"] == 1 and p["dow_ist"] == "Tuesday"
    assert p["distinct_id"] == row["user_id"] and p["function"] == "Sales"
    assert len(p["$insert_id"]) == 36
    assert "email" not in p and "name" not in p
    assert "sub_function" not in p          # None values are dropped


def test_insert_id_is_stable_per_user_session():
    row = {"user_id": "u1", "session_id": SID, "processed_module_id": PM, "content_type": "podcast",
           "started_at": datetime.now(timezone.utc).isoformat()}
    a = build_mixpanel_event(row, "t")["properties"]["$insert_id"]
    b = build_mixpanel_event(row, "t")["properties"]["$insert_id"]
    assert a == b


# ---- route-level validation -------------------------------------------------

def _client(monkeypatch, user_id="user-1"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import content_events
    from utils.auth import RequestAuth, get_request_auth_required

    captured = {}

    async def fake_ingest(uid, company_id, events):
        captured.update(uid=uid, events=events)
        return {"accepted": len(events), "rejected": []}

    monkeypatch.setattr("services.content_events_service.ingest_sessions", fake_ingest)
    app = FastAPI()
    app.include_router(content_events.router)
    app.dependency_overrides[get_request_auth_required] = lambda: RequestAuth(user_id=user_id, email="t@example.com", source="test")
    return TestClient(app), captured


def _body(**kw):
    ev = dict(session_id=SID, processed_module_id=PM, content_type="video", surface="web",
              watched_seconds=10, content_duration_seconds=100)
    ev.update(kw)
    return {"events": [ev]}


def test_route_uses_token_user_not_body(monkeypatch):
    client, captured = _client(monkeypatch)
    body = _body()
    body["events"][0]["user_id"] = "someone-else"       # must be ignored
    r = client.post("/api/content-events", json=body)
    assert r.status_code == 200 and captured["uid"] == "user-1"
    assert "user_id" not in captured["events"][0]


@pytest.mark.parametrize("bad", [
    dict(content_type="quiz"), dict(surface="tv"), dict(watched_seconds=-1),
    dict(watched_seconds=86401), dict(session_id="short"), dict(processed_module_id="nope"),
])
def test_route_rejects_invalid_events(monkeypatch, bad):
    client, _ = _client(monkeypatch)
    assert client.post("/api/content-events", json=_body(**bad)).status_code == 422


def test_route_rejects_oversized_or_empty_batch(monkeypatch):
    client, _ = _client(monkeypatch)
    assert client.post("/api/content-events", json={"events": []}).status_code == 422
    big = {"events": [_body(session_id=f"sess-{i:08d}")["events"][0] for i in range(21)]}
    assert client.post("/api/content-events", json=big).status_code == 422


def test_route_requires_auth_user():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import content_events
    from utils.auth import RequestAuth, get_request_auth_required

    app = FastAPI()
    app.include_router(content_events.router)
    app.dependency_overrides[get_request_auth_required] = lambda: RequestAuth(user_id=None, email=None, source="test")
    assert TestClient(app).post("/api/content-events", json=_body()).status_code == 401


# ---- ingest_sessions with a fake DB ----------------------------------------

class _Q:
    def __init__(self, db, table):
        self.db, self.table, self.op, self.payload, self.filters = db, table, "select", None, {}

    def select(self, *a, **k): return self
    def eq(self, k, v): self.filters[k] = v; return self
    def in_(self, k, v): self.filters[k] = list(v); return self
    def maybe_single(self): return self
    def upsert(self, rows, **k): self.op, self.payload = "upsert", rows; return self
    def update(self, p): self.op, self.payload = "update", p; return self

    def execute(self):
        class R: data = None
        r = R()
        if self.op == "upsert":
            self.db.upserts.extend(self.payload)
            r.data = self.payload
        elif self.op == "update":
            self.db.updates.append((self.table, self.payload))
        else:
            data = self.db.tables.get(self.table)
            if isinstance(data, list):
                for k, v in self.filters.items():
                    if isinstance(v, list):
                        data = [d for d in data if d.get(k) in v]
                    elif k in (data[0] if data else {}):
                        data = [d for d in data if d.get(k) == v]
            r.data = data
        return r


class _FakeDB:
    def __init__(self, tables):
        self.tables, self.upserts, self.updates = tables, [], []

    def table(self, name): return _Q(self, name)


@pytest.mark.anyio
async def test_ingest_rejects_unknown_module_and_merges_existing(monkeypatch):
    import services.content_events_service as svc

    db = _FakeDB({
        "users": {"company_id": "c1"},
        "training_modules": [{"module_id": "t1", "company_id": "c1"}, {"module_id": "t2", "company_id": "other"}],
        "processed_modules": [{"processed_module_id": PM, "original_module_id": "t1", "title": "Intro"}],
        "content_consumption_events": [{
            "session_id": SID, "user_id": "u1", "watched_seconds": 300, "max_position_seconds": 300,
            "content_duration_seconds": 600, "completed": False, "started_at": "2026-12-28T00:00:00+00:00",
        }],
    })
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)

    async def no_sync(*a, **k): return None
    monkeypatch.setattr(svc, "sync_audio_listen_duration", no_sync)

    events = [
        _ev(watched_seconds=100, max_position_seconds=100, content_type="video"),
        _ev(session_id="sess-99999999", processed_module_id=str(uuid.uuid4())),
    ]
    out = await svc.ingest_sessions("u1", None, events)

    assert out["accepted"] == 1
    assert out["rejected"] == [{"session_id": "sess-99999999", "reason": "unknown_module"}]
    row = db.upserts[0]
    assert row["watched_seconds"] == 300 and row["user_id"] == "u1" and row["company_id"] == "c1"
    assert row["module_title"] == "Intro" and row["training_module_id"] == "t1"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_ingest_rejects_other_company_module_and_unknown_tenant(monkeypatch):
    import services.content_events_service as svc

    foreign = str(uuid.uuid4())
    db = _FakeDB({
        "users": {"company_id": "c1"},
        "training_modules": [{"module_id": "t1", "company_id": "c1"}, {"module_id": "t2", "company_id": "other"}],
        "processed_modules": [
            {"processed_module_id": PM, "original_module_id": "t1", "title": "Mine"},
            {"processed_module_id": foreign, "original_module_id": "t2", "title": "Secret"},
        ],
        "content_consumption_events": [],
    })
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)

    async def no_sync(*a, **k): return None
    monkeypatch.setattr(svc, "sync_audio_listen_duration", no_sync)

    out = await svc.ingest_sessions("u1", "c1", [_ev(), _ev(session_id="sess-88888888", processed_module_id=foreign)])
    assert out["accepted"] == 1
    assert out["rejected"] == [{"session_id": "sess-88888888", "reason": "unknown_module"}]
    assert [r["module_title"] for r in db.upserts] == ["Mine"]

    db2 = _FakeDB({"users": {"company_id": None}})
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db2)
    out = await svc.ingest_sessions("u1", None, [_ev()])
    assert out["accepted"] == 0 and db2.upserts == []


def test_quiz_submit_event_shape():
    from services.mixpanel_forwarder import build_quiz_submit_event

    now = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)   # 01:30 IST Tuesday
    ev = build_quiz_submit_event("tok", "u1", PM, 7, 10, True, "module", "c1", "Intro",
                                 {"function": "Sales", "sub_function": None}, now=now)
    p = ev["properties"]
    assert ev["event"] == "quiz_submit"
    assert p["score_pct"] == 70.0 and p["pass"] is True
    assert p["hour_ist"] == 1 and p["dow_ist"] == "Tuesday"
    assert p["distinct_id"] == "u1" and p["function"] == "Sales" and len(p["$insert_id"]) == 36
    assert "sub_function" not in p and "email" not in p


def test_quiz_submit_event_unknown_pass_and_zero_max_score():
    from services.mixpanel_forwarder import build_quiz_submit_event

    ev = build_quiz_submit_event("tok", "u1", PM, 0, 0, None)
    p = ev["properties"]
    assert p["score_pct"] == 0.0 and "pass" not in p        # no division by zero; unknown pass omitted
    assert build_quiz_submit_event("tok", "u1", PM, 1, 2, False)["properties"]["pass"] is False
