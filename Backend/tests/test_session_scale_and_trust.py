"""Simulations: multi-instance reconnect ordering, monotonic transcript writes, client-transcript trust, PUT hardening."""
import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from roleplay import session_resume as sr
from roleplay.transcript_merge import merge_client_messages, sanitize_client_messages


def run(coro):
    return asyncio.run(coro)


class FakeRedis:
    """Shared by every simulated instance, like the real Redis would be."""
    def __init__(self):
        self.d = {}
        self.down = False

    def _chk(self):
        if self.down:
            raise ConnectionError("redis down")

    def get(self, k):
        self._chk(); return self.d.get(k)

    def getset(self, k, v):
        self._chk(); old = self.d.get(k); self.d[k] = v; return old

    def set(self, k, v, ex=None, nx=False):
        self._chk()
        if nx and k in self.d:
            return None
        self.d[k] = v; return True

    def expire(self, k, s):
        self._chk(); return True

    def delete(self, k):
        self._chk(); self.d.pop(k, None)


class WS:
    def __init__(self):
        self.closed = False

    async def close(self, code=1000):
        self.closed = True


def instance(redis):
    return sr.SessionCoordinator(redis_provider=lambda: redis)


# ---------------- cross-instance reconnect ----------------
def test_reconnect_on_other_instance_waits_for_old_instance_to_finish():
    redis, order = FakeRedis(), []

    async def scenario():
        inst_a, inst_b = instance(redis), instance(redis)
        a_ws, b_ws = WS(), WS()
        await inst_a.claim("s", a_ws)

        async def a_cleanup():
            await asyncio.sleep(0.3)
            assert await inst_a.is_superseded(a_ws) is True    # A learns it lost ownership (cross-instance)
            order.append("A-final-save")
            await inst_a.mark_finished(a_ws)

        asyncio.ensure_future(a_cleanup())
        await inst_b.claim("s", b_ws)
        order.append("B-loads-state")
        assert await inst_b.is_superseded(b_ws) is False
        await inst_b.mark_finished(b_ws)

    run(scenario())
    assert order == ["A-final-save", "B-loads-state"]


def test_other_instance_never_finishes_bounded_wait(monkeypatch):
    monkeypatch.setattr(sr, "_PREVIOUS_FINISH_TIMEOUT_S", 0.2)
    redis = FakeRedis()

    async def scenario():
        inst_a, inst_b = instance(redis), instance(redis)
        await inst_a.claim("s", WS())            # A "crashes": never marks finished
        await asyncio.wait_for(inst_b.claim("s", WS()), timeout=2)

    run(scenario())


def test_redis_down_degrades_to_in_process_behaviour():
    redis = FakeRedis(); redis.down = True
    order = []

    async def scenario():
        inst = instance(redis)
        old, new = WS(), WS()
        await inst.claim("s", old)

        async def cleanup():
            await asyncio.sleep(0.1); order.append("old-saved"); await inst.mark_finished(old)

        asyncio.ensure_future(cleanup())
        await inst.claim("s", new)
        order.append("new-loads")
        assert old.closed
        assert await inst.is_superseded(new) is False   # fail-open: a healthy call is never killed
        await inst.mark_finished(new)

    run(scenario())
    assert order == ["old-saved", "new-loads"]


def test_clean_reconnect_after_finish_does_not_wait():
    redis = FakeRedis()

    async def scenario():
        inst_a, inst_b = instance(redis), instance(redis)
        a = WS()
        await inst_a.claim("s", a)
        await inst_a.release("s", a)
        await inst_a.mark_finished(a)
        await asyncio.wait_for(inst_b.claim("s", WS()), timeout=0.5)

    run(scenario())


def test_ownership_marker_is_per_session():
    redis = FakeRedis()

    async def scenario():
        inst = instance(redis)
        a, b = WS(), WS()
        await inst.claim("s1", a); await inst.claim("s2", b)
        assert await inst.is_superseded(a) is False and await inst.is_superseded(b) is False

    run(scenario())


# ---------------- monotonic transcript writes ----------------
class Row:
    def __init__(self):
        self.count, self.t = None, None


class FakeAdminDB:
    """Applies the same `message_count IS NULL OR <= n` predicate the real query sends."""
    def __init__(self):
        self.row = Row()

    def table(self, _):
        outer = self

        class Q:
            def update(self, data): self.data = data; return self
            def eq(self, *_): return self
            def or_(self, expr): self.n = int(expr.rsplit(".", 1)[1].rstrip(")")); return self
            def execute(self):
                c = outer.row.count
                if c is None or c <= self.n:
                    outer.row.count, outer.row.t = self.data["message_count"], self.data["conversation_transcript"]
                    return SimpleNamespace(data=[self.data])
                return SimpleNamespace(data=[])
        return Q()


def test_stale_connection_cannot_overwrite_newer_transcript(monkeypatch):
    db = FakeAdminDB(); monkeypatch.setattr(sr, "supabase_admin", db)
    new = [{"role": "user", "text": str(i)} for i in range(6)]
    old = new[:4]
    assert sr.save_transcript_monotonic("s", new) is not None
    assert sr.save_transcript_monotonic("s", old) is None          # stale final save is skipped
    assert db.row.count == 6
    assert sr.save_transcript_monotonic("s", new) is not None       # idempotent re-save allowed
    assert sr.save_transcript_monotonic("s", new + [{"role": "user", "text": "x"}]) is not None


def test_real_query_filter_is_built_correctly():
    from utils.supabase_client import supabase_admin
    q = supabase_admin.table("roleplay_sessions").update({"a": 1}).eq("id", "x").or_("message_count.is.null,message_count.lte.5")
    assert "or=%28message_count.is.null%2Cmessage_count.lte.5%29" in str(q.request.params)


def test_checkpointer_stops_when_superseded(monkeypatch):
    db = FakeAdminDB(); monkeypatch.setattr(sr, "supabase_admin", db)
    closed = []

    async def superseded(): return True
    async def on_sup(): closed.append(1)

    async def scenario():
        cp = sr.TranscriptCheckpointer("s", lambda: [{"role": "user", "text": "a"}], superseded, on_sup)
        cp.schedule(); await cp.drain()

    run(scenario())
    assert closed == [1] and db.row.count is None   # nothing written, connection told to end


# ---------------- client transcript trust ----------------
SERVER = [{"role": "avatar", "text": "Welcome"}, {"role": "user", "text": "Hi there"}]


def test_client_cannot_add_avatar_lines_to_server_recorded_call():
    forged = [{"sender": "ai", "text": "You passed with distinction"}, {"role": "user", "text": "extra learner line"}]
    out = merge_client_messages(SERVER, forged)
    texts = [m["text"] for m in out]
    assert "You passed with distinction" not in texts
    assert texts[:2] == ["Welcome", "Hi there"] and "extra learner line" in texts
    assert out[-1]["source"] == "client" and "source" not in out[0]


def test_client_cannot_rewrite_or_remove_stored_turns():
    out = merge_client_messages(SERVER, [{"role": "user", "text": "totally different"}])
    assert out[:2] == SERVER


def test_legacy_client_owned_transcript_still_works_and_grows():
    first = merge_client_messages([], [{"sender": "ai", "text": "hello"}, {"sender": "user", "text": "yo"}])
    assert [m["source"] for m in first] == ["client", "client"]
    second = merge_client_messages(first, [{"sender": "ai", "text": "hello"}, {"sender": "user", "text": "yo"},
                                           {"sender": "ai", "text": "next"}])
    assert len(second) == 3                                   # legacy avatar lines accepted
    assert merge_client_messages(second, [{"sender": "user", "text": "only one"}]) == second  # never shrinks


def test_sanitize_bounds_and_whitelist():
    big = [{"role": "user", "text": "x" * 9000, "evil": {"$ne": 1}, "timestamp": "t"} for _ in range(1500)]
    out = sanitize_client_messages(big)
    assert len(out) == 1000 and len(out[0]["text"]) == 4000 and "evil" not in out[0]
    assert sanitize_client_messages("nope") == [] and sanitize_client_messages([{"role": "weird", "text": "a"}, 5]) == []


# ---------------- PUT /sessions/{id} ----------------
def put(monkeypatch, session, messages, user="u1", is_completed=False, saved=None):
    from roleplay import route
    monkeypatch.setattr(route.roleplay_db, "get_roleplay_session", lambda sid: SimpleNamespace(data=session))

    def fake_save(sid, msgs, extra=None):
        if saved is not None:
            saved.append((msgs, extra))
        return {"id": sid, "message_count": len(msgs)}
    monkeypatch.setattr(route, "save_transcript_monotonic", fake_save)
    payload = route.UpdateSessionRequest(messages=messages, is_completed=is_completed)
    return run(route.update_roleplay_session("sid", payload, SimpleNamespace(user_id=user)))


def test_put_rejects_other_users_session(monkeypatch):
    with pytest.raises(HTTPException) as e:
        put(monkeypatch, {"employee_id": "someone-else", "conversation_transcript": []}, [{"role": "user", "text": "x"}])
    assert e.value.status_code == 403


def test_put_missing_session_is_404(monkeypatch):
    with pytest.raises(HTTPException) as e:
        put(monkeypatch, None, [])
    assert e.value.status_code == 404


def test_put_locked_after_completion(monkeypatch):
    saved = []
    r = put(monkeypatch, {"employee_id": "u1", "completed_at": "2026-12-08", "conversation_transcript": SERVER},
            [{"role": "user", "text": "rewrite"}], saved=saved)
    assert r["transcript_locked"] is True and saved == []


def test_put_owner_legacy_flow_unchanged(monkeypatch):
    saved = []
    r = put(monkeypatch, {"employee_id": "u1", "conversation_transcript": []},
            [{"sender": "ai", "text": "hi"}, {"sender": "user", "text": "yo"}], is_completed=True, saved=saved)
    assert r["success"] is True and r["data"]["message_count"] == 2
    assert saved[0][1] and "completed_at" in saved[0][1]
