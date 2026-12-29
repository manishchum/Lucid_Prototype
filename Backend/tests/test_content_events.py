"""Tests for podcast/video session ingestion."""
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.content_events_service import build_session_row, normalize_language

SID = "sess-12345678"
PM = str(uuid.uuid4())


def _ev(**kw):
    base = dict(
        session_id=SID, processed_module_id=PM, content_type="podcast", surface="mobile",
        language="en", watched_seconds=60, content_duration_seconds=600,
        max_position_seconds=60, reached_end=False,
        # a believable start (1 h ago) so the elapsed-time sanity check treats the event as verified
        started_at=datetime.now(timezone.utc) - timedelta(hours=1),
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
    done = build_session_row(_ev(watched_seconds=300, max_position_seconds=600, reached_end=True))
    assert done["completed"] is True and done["progress_pct"] == 100.0
    # the end flag alone (10 s of real play) is not enough
    assert build_session_row(_ev(watched_seconds=10, reached_end=True))["completed"] is False


def test_late_flush_never_shrinks_session():
    first = build_session_row(_ev(watched_seconds=300, max_position_seconds=300))
    merged = build_session_row(_ev(watched_seconds=100, max_position_seconds=100), existing=first)
    assert merged["watched_seconds"] == 300
    assert merged["max_position_seconds"] == 300
    assert merged["started_at"] == first["started_at"]


def test_completed_is_sticky():
    first = build_session_row(_ev(watched_seconds=320, max_position_seconds=600, reached_end=True))
    assert first["completed"] is True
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


# ---- route-level validation -------------------------------------------------

def _client(monkeypatch, user_id="user-1"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routes import content_events
    from utils.auth import RequestAuth, get_request_auth_required

    captured = {}

    async def fake_ingest(uid, company_id, events, client_sent_at=None):
        captured.update(uid=uid, events=events, client_sent_at=client_sent_at)
        return {"accepted": len(events), "rejected": []}

    monkeypatch.setattr("services.content_events_service.ingest_sessions", fake_ingest)
    monkeypatch.setattr("services.content_events_service.enforce_ingest_limits", lambda uid, n: None)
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


# ---- Phase 2/3 rules: end rule, progress floor, clock skew, rate limits -------------------------

def test_reached_end_is_ignored_without_real_play():
    # the client says "reached end" after only 20% really played (e.g. dragged to the end)
    row = build_session_row(_ev(watched_seconds=120, content_duration_seconds=600,
                                max_position_seconds=600, reached_end=True))
    assert row["completed"] is False
    assert row["progress_pct"] == 100.0   # the furthest point is still recorded from the position (skip)


def test_reached_end_counts_after_half_played():
    row = build_session_row(_ev(watched_seconds=330, content_duration_seconds=600,
                                max_position_seconds=600, reached_end=True))
    assert row["completed"] is True and row["progress_pct"] == 100.0


def test_progress_never_decreases_on_later_flush():
    existing = {"watched_seconds": 400, "max_position_seconds": 500, "content_duration_seconds": 600,
                "progress_pct": 100.0, "completed": True, "started_at": "2026-12-29T00:00:00+00:00"}
    row = build_session_row(_ev(watched_seconds=100, max_position_seconds=100, reached_end=False), existing)
    assert row["progress_pct"] == 100.0 and row["completed"] is True


def test_clock_skew_helper():
    from services.content_events_service import clock_skew_seconds
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    assert clock_skew_seconds(None, now) == 0.0
    assert clock_skew_seconds(now - timedelta(seconds=30), now) == 0.0          # inside tolerance
    assert clock_skew_seconds(now - timedelta(hours=3), now) == 3 * 3600        # device 3 h behind
    assert clock_skew_seconds(now + timedelta(hours=2), now) == -2 * 3600       # device 2 h ahead
    assert clock_skew_seconds(datetime(2026, 12, 29, 10, 0), now) == 0.0        # naive treated as UTC


def test_started_at_is_corrected_by_skew():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    device_now = now - timedelta(hours=3)                       # device clock is 3 h behind
    started_on_device = device_now - timedelta(minutes=20)
    row = build_session_row(_ev(started_at=started_on_device), now=now, skew_seconds=3 * 3600)
    assert row["started_at"] == (now - timedelta(minutes=20)).isoformat()


def test_started_at_without_skew_is_kept_and_far_future_or_old_is_restamped():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    ok = build_session_row(_ev(started_at=now - timedelta(days=3)), now=now)
    assert ok["started_at"] == (now - timedelta(days=3)).isoformat()
    assert build_session_row(_ev(started_at=now + timedelta(days=1)), now=now)["started_at"] == now.isoformat()
    assert build_session_row(_ev(started_at=now - timedelta(days=9)), now=now)["started_at"] == now.isoformat()
    # a few seconds ahead of the server is clamped to now, not rejected
    assert build_session_row(_ev(started_at=now + timedelta(seconds=20)), now=now)["started_at"] == now.isoformat()


def test_route_accepts_client_sent_at(monkeypatch):
    client, captured = _client(monkeypatch)
    body = _body()
    body["client_sent_at"] = "2026-12-29T05:10:00Z"
    assert client.post("/api/content-events", json=body).status_code == 200
    assert captured["client_sent_at"].year == 2026
    body["client_sent_at"] = "garbage"
    assert client.post("/api/content-events", json=body).status_code == 422


class _FakeRedis:
    def __init__(self):
        self.v, self.ttls = {}, {}

    def incr(self, k):
        self.v[k] = self.v.get(k, 0) + 1
        return self.v[k]

    def incrby(self, k, n):
        self.v[k] = self.v.get(k, 0) + n
        return self.v[k]

    def expire(self, k, s):
        self.ttls[k] = s

    def ttl(self, k):
        return self.ttls.get(k, -1)


def test_rate_limit_per_minute_and_per_day(monkeypatch):
    from fastapi import HTTPException
    from services import content_events_service as svc

    fake = _FakeRedis()
    monkeypatch.setattr("utils.redis_client.redis_client", fake)
    for _ in range(svc.INGEST_REQUESTS_PER_MINUTE):
        svc.enforce_ingest_limits("u1", 1)
    with pytest.raises(HTTPException) as e:
        svc.enforce_ingest_limits("u1", 1)
    assert e.value.status_code == 429 and e.value.headers["Retry-After"] == "60"

    fake2 = _FakeRedis()
    monkeypatch.setattr("utils.redis_client.redis_client", fake2)
    with pytest.raises(HTTPException) as e:
        svc.enforce_ingest_limits("u2", svc.INGEST_SNAPSHOTS_PER_DAY + 1)
    assert e.value.status_code == 429


def test_rate_limit_fails_open_when_redis_is_down(monkeypatch):
    from services import content_events_service as svc

    class Broken:
        def incr(self, *a):
            raise ConnectionError("down")

    monkeypatch.setattr("utils.redis_client.redis_client", Broken())
    svc.enforce_ingest_limits("u1", 5)        # must not raise


def test_watched_is_bounded_by_real_elapsed_time():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    # session started 60 s ago but claims 500 s watched of a 600 s file -> bounded to 60*4 + 120 = 360
    row = build_session_row(_ev(started_at=now - timedelta(seconds=60), watched_seconds=500,
                                max_position_seconds=500), now=now)
    assert row["watched_seconds"] == 360
    assert row["metadata"]["watched_elapsed_capped"] is True and row["metadata"]["raw_watched_seconds"] == 500


def test_untrusted_start_on_first_flush_is_capped_and_flagged_not_skipped():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    # no started_at at all (a client trying to dodge the elapsed check): conservative cap, flagged
    row = build_session_row(_ev(started_at=None, watched_seconds=500, max_position_seconds=500), now=now)
    assert row["watched_seconds"] == 120 and row["metadata"]["start_unverified"] is True
    assert row["completed"] is False
    # implausible start (a day in the future): same treatment
    row = build_session_row(_ev(started_at=now + timedelta(days=1), watched_seconds=500), now=now)
    assert row["watched_seconds"] == 120 and row["metadata"]["start_unverified"] is True


def test_growth_between_flushes_is_bounded_by_server_time():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    existing = {"watched_seconds": 100, "max_position_seconds": 100, "content_duration_seconds": 600,
                "progress_pct": 16.67, "completed": False,
                "started_at": (now - timedelta(hours=1)).isoformat(),
                "updated_at": (now - timedelta(seconds=10)).isoformat()}
    # 10 s after the last flush the client claims 600 s: allowed = 100 + 10*4 + 120 = 260
    row = build_session_row(_ev(watched_seconds=600, max_position_seconds=600), existing, now=now)
    assert row["watched_seconds"] == 260
    # a normal 30 s later flush is untouched
    ok = build_session_row(_ev(watched_seconds=130, max_position_seconds=130),
                           {**existing, "updated_at": (now - timedelta(seconds=30)).isoformat()}, now=now)
    assert ok["watched_seconds"] == 130


def test_elapsed_cap_uses_the_first_start_on_merge():
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    existing = {"watched_seconds": 100, "max_position_seconds": 100, "content_duration_seconds": 600,
                "progress_pct": 16.67, "completed": False,
                "started_at": (now - timedelta(minutes=30)).isoformat()}
    row = build_session_row(_ev(watched_seconds=400, max_position_seconds=400), existing, now=now)
    assert row["watched_seconds"] == 400                      # 30 min elapsed easily allows it
    assert row["started_at"] == existing["started_at"]


# ---- audio_listen_duration sync keeps purged seconds -----------------------------------------------------

class _SyncQuery:
    def __init__(self, db, name):
        self.db, self.name, self.is_update, self.payload = db, name, False, None

    def select(self, *_):
        return self

    def eq(self, *_):
        return self

    def maybe_single(self):
        return self

    def update(self, payload):
        self.is_update, self.payload = True, payload
        return self

    def execute(self):
        class R:
            data = None
        r = R()
        if self.is_update:
            self.db.updates.append((self.name, self.payload))
        elif self.name == "content_consumption_events":
            r.data = [{"watched_seconds": 120}, {"watched_seconds": 80}]
        elif self.name == "content_listen_baseline":
            if self.db.baseline_missing:
                raise RuntimeError("relation does not exist")
            r.data = {"podcast_seconds": 500}
        elif self.name == "module_progress":
            r.data = {"module_progress_id": "mp1", "audio_listen_duration": 0}
        return r


class _SyncDB:
    def __init__(self, baseline_missing=False):
        self.updates, self.baseline_missing = [], baseline_missing

    def table(self, name):
        return _SyncQuery(self, name)


@pytest.mark.anyio
async def test_sync_adds_the_purged_baseline_to_live_sessions(monkeypatch):
    from services import content_events_service as svc

    db = _SyncDB()
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)
    monkeypatch.setattr("utils.redis_client.invalidate_dashboard_cache", lambda uid: None)
    await svc.sync_audio_listen_duration("u1", "pm1")
    assert ("module_progress", {"audio_listen_duration": 700}) in db.updates      # 120 + 80 live + 500 purged


@pytest.mark.anyio
async def test_sync_works_before_the_baseline_table_exists(monkeypatch):
    from services import content_events_service as svc

    db = _SyncDB(baseline_missing=True)
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)
    monkeypatch.setattr("utils.redis_client.invalidate_dashboard_cache", lambda uid: None)
    await svc.sync_audio_listen_duration("u1", "pm1")
    assert ("module_progress", {"audio_listen_duration": 200}) in db.updates
