"""Phase 1: claims-version counters, version-checked identity cache, server-set claims (no real Redis/Firebase)."""
import pytest

from utils import claims_version as cv
from utils import firebase_claims as fc
from utils import auth_bridge as ab


class FakeRedis:
    def __init__(self):
        self.data = {}
        self.broken = False

    def _chk(self):
        if self.broken:
            raise RuntimeError("redis down")

    def incr(self, k):
        self._chk(); self.data[k] = int(self.data.get(k, 0)) + 1; return self.data[k]

    def mget(self, keys):
        self._chk(); return [None if k not in self.data else str(self.data[k]) for k in keys]

    def set(self, k, v, nx=False, ex=None):
        self._chk()
        if nx and k in self.data:
            return None
        self.data[k] = v
        return True


@pytest.fixture
def redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(cv, "_redis", lambda: r)
    return r


# ---------- counters ----------

def test_cv_is_sum_and_every_bump_increases_it(redis):
    assert cv.current_cv("u1", "c1") == 0
    cv.bump_user("u1");   assert cv.current_cv("u1", "c1") == 1
    cv.bump_company("c1"); assert cv.current_cv("u1", "c1") == 2
    cv.bump_user("u2")     # another user: unrelated
    assert cv.current_cv("u1", "c1") == 2
    assert cv.current_cv("u2", "c1") == 2  # u2: its own bump (1) + the shared company counter (1)


def test_cv_unknown_when_redis_down_and_bumps_never_raise(redis):
    redis.broken = True
    assert cv.current_cv("u1", "c1") is None
    cv.bump_user("u1"); cv.bump_company("c1")  # must not raise


def test_bump_ignores_missing_ids(redis):
    cv.bump_user(None); cv.bump_company(""); assert redis.data == {}


# ---------- identity cache is version checked ----------

class Env:
    def __init__(self, monkeypatch, redis):
        self.db_reads = 0
        self.active = True
        self.company = "c1"
        self.l2 = {}
        monkeypatch.setattr(ab, "_USER_CONTEXT_L1_CACHE", {})
        monkeypatch.setattr(ab, "get_cache", lambda k: self.l2.get(k))
        monkeypatch.setattr(ab, "set_cache", lambda k, v, ttl=300: self.l2.__setitem__(k, v))
        monkeypatch.setattr(ab, "get_service_supabase_client", lambda: object())

        def fake_resolve(client, **kw):
            self.db_reads += 1
            if not self.active:
                return None
            return ab.BridgeUserContext(user_id="u1", email="a@b.c", company_id=self.company, firebase_uid="fb1", claims=kw["claims"])

        monkeypatch.setattr(ab, "_resolve_user_context_by_identity", fake_resolve)


CLAIMS = {"uid": "fb1", "email": "a@b.c"}


def test_second_request_is_served_from_cache_without_db(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    ab.resolve_user_context_from_claims(CLAIMS)
    reads_after_fill = e.db_reads
    ab.resolve_user_context_from_claims(CLAIMS)
    ab.resolve_user_context_from_claims(CLAIMS)
    assert e.db_reads == reads_after_fill  # cache hits, no database


def test_deactivation_takes_effect_on_the_very_next_request(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    assert ab.resolve_user_context_from_claims(CLAIMS).user_id == "u1"
    e.active = False
    cv.bump_user("u1")  # what delete_user does after the write commits
    with pytest.raises(ab.BridgeResolutionError):
        ab.resolve_user_context_from_claims(CLAIMS)


def test_without_a_bump_a_cached_identity_keeps_working(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    ab.resolve_user_context_from_claims(CLAIMS)
    e.active = False  # database changed but nobody bumped: documents why every mutation must bump
    assert ab.resolve_user_context_from_claims(CLAIMS).user_id == "u1"


def test_company_move_is_picked_up_after_bump(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    assert ab.resolve_user_context_from_claims(CLAIMS).company_id == "c1"
    e.company = "c2"; cv.bump_user("u1")
    assert ab.resolve_user_context_from_claims(CLAIMS).company_id == "c2"


def test_company_bump_invalidates_every_user_of_that_company(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    ab.resolve_user_context_from_claims(CLAIMS)
    before = e.db_reads
    cv.bump_company("c1")  # add-on / tier / active change
    ab.resolve_user_context_from_claims(CLAIMS)
    assert e.db_reads > before


def test_redis_outage_fails_open_and_keeps_serving_cache(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    ab.resolve_user_context_from_claims(CLAIMS)
    redis.broken = True
    reads = e.db_reads
    assert ab.resolve_user_context_from_claims(CLAIMS).user_id == "u1"
    assert e.db_reads == reads


def test_old_cache_entries_without_a_version_are_rebuilt_once(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    e.l2["auth:fb1"] = {"user_id": "u1", "email": "a@b.c", "company_id": "c1", "firebase_uid": "fb1"}  # pre-Phase-1 entry
    ab.resolve_user_context_from_claims(CLAIMS)
    assert e.db_reads >= 1
    assert e.l2["auth:fb1"]["ver"] is not None


def test_change_racing_with_the_fill_is_not_cached_with_a_trusted_version(monkeypatch, redis):
    e = Env(monkeypatch, redis)
    calls = {"n": 0}
    real = ab._resolve_user_context_by_identity

    def racing(client, **kw):
        calls["n"] += 1
        ctx = real(client, **kw)
        if calls["n"] == 1:
            e.company = "c2"  # company changes between the first read and the second
        return ctx

    monkeypatch.setattr(ab, "_resolve_user_context_by_identity", racing)
    ctx = ab.resolve_user_context_from_claims(CLAIMS)
    assert e.l2["auth:fb1"]["ver"] is None  # untrusted: forces a rebuild on the next request


# ---------- server-set claims ----------

def test_desired_claims_never_use_the_colliding_user_id_name():
    d = fc.desired_claims("u1", "c1", 4)
    assert d == {"role": "authenticated", "app_user_id": "u1", "app_company_id": "c1", "app_cv": 4}
    assert "user_id" not in d and "company_id" not in d


def test_merge_keeps_foreign_claims_and_drops_legacy_spike_keys():
    existing = {"someOtherClaim": 1, "user_id": "x", "company_id": "y", "app_cv": 1}
    out = fc.merge_claims(existing, fc.desired_claims("u1", None, 2))
    assert out == {"someOtherClaim": 1, "role": "authenticated", "app_user_id": "u1", "app_cv": 2}


def test_token_match_detects_stale_company_and_version():
    tok = {"role": "authenticated", "app_user_id": "u1", "app_company_id": "c1", "app_cv": 3}
    assert fc.token_claims_match(tok, "u1", "c1", 3)
    assert not fc.token_claims_match(tok, "u1", "c2", 3)
    assert not fc.token_claims_match(tok, "u1", "c1", 4)
    assert not fc.token_claims_match({"app_user_id": "u1"}, "u1", "c1", 3)


def test_sync_is_off_by_default_and_respects_allowlist(monkeypatch):
    monkeypatch.delenv("AUTH_CLAIMS_SYNC_ENABLED", raising=False)
    assert not fc.sync_enabled_for("u1")
    monkeypatch.setenv("AUTH_CLAIMS_SYNC_ENABLED", "true")
    assert fc.sync_enabled_for("u1")
    monkeypatch.setenv("AUTH_CLAIMS_SYNC_USER_IDS", "u9, u2")
    assert not fc.sync_enabled_for("u1") and fc.sync_enabled_for("u2")


def test_refresh_needed_starts_one_debounced_background_sync(monkeypatch, redis):
    import asyncio
    asyncio.run(_debounce_case(monkeypatch, redis))


async def _debounce_case(monkeypatch, redis):
    monkeypatch.setenv("AUTH_CLAIMS_SYNC_ENABLED", "true")
    monkeypatch.delenv("AUTH_CLAIMS_SYNC_USER_IDS", raising=False)
    import utils.redis_client as rc
    monkeypatch.setattr(rc, "redis_client", redis)
    synced = []
    monkeypatch.setattr(fc, "sync_user_claims", lambda *a: synced.append(a) or True)
    tok = {"firebase": {"x": 1}, "uid": "fb1", "sub": "fb1"}  # a Firebase token with no app claims yet
    assert fc.claims_refresh_needed(tok, "u1", "c1") is True
    assert fc.claims_refresh_needed(tok, "u1", "c1") is True  # still stale for this token...
    import asyncio
    for _ in range(200):  # wait (up to 2s) for the background thread instead of a fixed short sleep
        if synced:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)  # leave room for a (wrong) second sync to show up
    assert len(synced) == 1  # ...but only one sync was started (debounce)


def test_refresh_not_needed_when_disabled_or_not_firebase(monkeypatch, redis):
    monkeypatch.delenv("AUTH_CLAIMS_SYNC_ENABLED", raising=False)
    assert fc.claims_refresh_needed({"firebase": {}, "uid": "fb1"}, "u1", "c1") is False
    monkeypatch.setenv("AUTH_CLAIMS_SYNC_ENABLED", "true")
    assert fc.claims_refresh_needed({"uid": "fb1"}, "u1", "c1") is False  # Supabase-minted token: no 'firebase' key


# ---------- claims are only minted for linked or verified identities (security review fixes) ----------

class _Q:
    def __init__(self, data): self._d = data
    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self._d; return r


class _Client:
    def __init__(self, mapped=None, legacy=None, boom=False):
        self.mapped, self.legacy, self.boom = mapped, legacy, boom
    def table(self, name):
        if self.boom:
            raise RuntimeError("db down")
        return _Q(self.mapped if name == "user_firebase_uids" else self.legacy)


def _trust(monkeypatch, client, verified):
    monkeypatch.setattr(ab, "get_service_supabase_client", lambda: client)
    return fc._identity_is_trusted("fb1", "u1", verified)


def test_linked_to_the_same_user_is_trusted_even_if_email_unverified(monkeypatch):
    assert _trust(monkeypatch, _Client(mapped=[{"user_id": "u1"}]), False) is True


def test_linked_to_a_different_user_is_never_trusted(monkeypatch):
    assert _trust(monkeypatch, _Client(mapped=[{"user_id": "someone-else"}]), True) is False


def test_legacy_users_firebase_uid_link_is_trusted(monkeypatch):
    assert _trust(monkeypatch, _Client(mapped=[], legacy=[{"user_id": "u1"}]), False) is True


def test_unlinked_identity_needs_a_verified_email(monkeypatch):
    assert _trust(monkeypatch, _Client(mapped=[], legacy=[]), False) is False  # unverified email match: no claim
    assert _trust(monkeypatch, _Client(mapped=[], legacy=[]), True) is True


def test_trust_lookup_failure_never_mints(monkeypatch):
    assert _trust(monkeypatch, _Client(boom=True), True) is False


def test_email_identity_lookup_is_an_exact_match_not_a_pattern():
    import inspect
    src = inspect.getsource(ab._resolve_user_context_by_identity)
    assert 'ilike("email"' not in src and ".ilike(" not in src.split("else:")[-1]
    assert '.eq("email", value)' in src
