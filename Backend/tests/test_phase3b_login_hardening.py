"""Phase 3b (lockout, OTP hardening, trusted client IP) plus the fixes from the Phase 3a security review."""
import asyncio
import threading
import types
from datetime import datetime, timedelta, timezone

import bcrypt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from utils import login_lockout as L
from utils import otp_service as O
from utils import password_policy as P

U1 = "11111111-1111-1111-1111-111111111111"
U2 = "22222222-2222-2222-2222-222222222222"


class FakeRedis:
    """Just enough Redis; every operation is atomic (one lock), like the real thing."""

    def __init__(self):
        self.d, self.ttls, self.lock = {}, {}, threading.Lock()

    def incr(self, k):
        with self.lock:
            self.d[k] = int(self.d.get(k, 0)) + 1
            return self.d[k]

    def get(self, k):
        with self.lock:
            v = self.d.get(k)
            return None if v is None else str(v)

    def setex(self, k, ttl, v):
        with self.lock:
            self.d[k], self.ttls[k] = v, ttl

    def expire(self, k, ttl):
        with self.lock:
            if k in self.d:
                self.ttls[k] = ttl

    def ttl(self, k):
        with self.lock:
            if k not in self.d:
                return -2
            return self.ttls.get(k, -1)

    def delete(self, *keys):
        with self.lock:
            n = 0
            for k in keys:
                if k in self.d:
                    del self.d[k]
                    self.ttls.pop(k, None)
                    n += 1
            return n

    def exists(self, k):
        with self.lock:
            return int(k in self.d)


@pytest.fixture
def redis(monkeypatch):
    r = FakeRedis()
    import utils.redis_client as RC
    monkeypatch.setattr(RC, "redis_client", r)
    monkeypatch.setattr(O, "redis_client", r)
    return r


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("AUTH_ACCOUNT_LOCKOUT", "AUTH_LOCKOUT_MAX_FAILURES", "AUTH_LOCKOUT_WINDOW_SECONDS", "AUTH_LOCKOUT_SECONDS",
              "AUTH_OTP_HARDENING", "TRUSTED_PROXY_HOPS", "AUTH_ONE_TIME_PASSWORD", "AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEFAULT_PASSWORD", "shared-default-1")


# =============================================================== lockout

def test_lockout_is_inert_while_off(redis):
    for _ in range(20):
        assert L.register_failure("a@b.co") is False
    L.enforce("a@b.co")
    assert redis.d == {}


def test_account_locks_after_the_configured_failures(redis, monkeypatch):
    monkeypatch.setenv("AUTH_ACCOUNT_LOCKOUT", "true")
    for i in range(4):
        assert L.register_failure("a@b.co") is False
        L.enforce("a@b.co")
    assert L.attempts_left("a@b.co") == 1
    assert L.register_failure("a@b.co") is True
    with pytest.raises(HTTPException) as e:
        L.enforce("a@b.co")
    assert e.value.status_code == 429 and int(e.value.headers["Retry-After"]) > 0
    L.enforce("someone-else@b.co")                      # other accounts are unaffected


def test_a_correct_password_resets_the_count(redis, monkeypatch):
    monkeypatch.setenv("AUTH_ACCOUNT_LOCKOUT", "true")
    for _ in range(4):
        L.register_failure("a@b.co")
    L.register_success("a@b.co")
    assert L.attempts_left("a@b.co") == 5


def test_keys_hold_a_hash_not_the_address_and_ignore_case(redis, monkeypatch):
    monkeypatch.setenv("AUTH_ACCOUNT_LOCKOUT", "true")
    L.register_failure("Victim@Example.com")
    assert all("victim" not in k.lower() and "@" not in k for k in redis.d)
    L.register_failure(" victim@example.COM ")
    assert L.attempts_left("victim@example.com") == 3


def test_settings_are_tunable_and_bad_values_fall_back(monkeypatch):
    monkeypatch.setenv("AUTH_LOCKOUT_MAX_FAILURES", "3")
    monkeypatch.setenv("AUTH_LOCKOUT_SECONDS", "nonsense")
    assert L.max_failures() == 3 and L.lock_seconds() == 900


def test_lockout_fails_open_when_redis_is_down(monkeypatch):
    monkeypatch.setenv("AUTH_ACCOUNT_LOCKOUT", "true")

    class Dead:
        def __getattr__(self, name):
            raise RuntimeError("redis down")

    import utils.redis_client as RC
    monkeypatch.setattr(RC, "redis_client", Dead())
    assert L.register_failure("a@b.co") is False
    L.enforce("a@b.co")


def _login(monkeypatch, password, stored_hash=None, default_hash_user=False):
    import routes.auth as R
    import utils.supabase_client as SC
    import utils.db.users_db as UD

    stored = stored_hash or bcrypt.hashpw(b"their-own-pass", bcrypt.gensalt()).decode()
    if default_hash_user:
        stored = bcrypt.hashpw(b"shared-default-1", bcrypt.gensalt()).decode()   # an account created with the default
    rows = [{"user_id": U1, "email": "a@b.co", "name": "A", "company_id": "c1", "password": stored,
             "firebase_uid": "fb1", "is_active": True}]

    class Q:
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, *a): return self
        def execute(self): return types.SimpleNamespace(data=rows)

    monkeypatch.setattr(SC, "supabase_admin", types.SimpleNamespace(table=lambda n: Q()), raising=False)
    monkeypatch.setattr(UD, "DEFAULT_PASSWORD", "shared-default-1")

    async def no_limit(**kw): return None

    monkeypatch.setattr(R, "check_rate_limit", no_limit)
    monkeypatch.setattr(R, "_ensure_firebase_admin_initialized", lambda: None)
    monkeypatch.setattr(R, "get_client_ip", lambda r: "1.2.3.4")
    req = types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host="1.2.3.4"))
    body = R.PasswordLoginRequest(email="a@b.co", password=password)
    return asyncio.run(R.password_login(body, types.SimpleNamespace(add_task=lambda *a, **k: None), req))


def test_password_login_locks_the_account_even_for_the_right_password(redis, monkeypatch):
    monkeypatch.setenv("AUTH_ACCOUNT_LOCKOUT", "true")
    for _ in range(5):
        with pytest.raises(HTTPException) as e:
            _login(monkeypatch, "wrong-guess")
        assert e.value.status_code == 401
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "their-own-pass")
    assert e.value.status_code == 429


def test_unknown_addresses_are_counted_too(redis, monkeypatch):
    monkeypatch.setenv("AUTH_ACCOUNT_LOCKOUT", "true")
    import routes.auth as R
    import utils.supabase_client as SC

    class Q:
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, *a): return self
        def execute(self): return types.SimpleNamespace(data=[])

    monkeypatch.setattr(SC, "supabase_admin", types.SimpleNamespace(table=lambda n: Q()), raising=False)

    async def no_limit(**kw): return None

    monkeypatch.setattr(R, "check_rate_limit", no_limit)
    monkeypatch.setattr(R, "get_client_ip", lambda r: "9.9.9.9")
    req = types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host="9.9.9.9"))
    for _ in range(5):
        with pytest.raises(HTTPException) as e:
            asyncio.run(R.password_login(R.PasswordLoginRequest(email="ghost@x.co", password="x"), types.SimpleNamespace(add_task=lambda *a, **k: None), req))
        assert e.value.status_code == 401
    with pytest.raises(HTTPException) as e:
        asyncio.run(R.password_login(R.PasswordLoginRequest(email="ghost@x.co", password="x"), types.SimpleNamespace(add_task=lambda *a, **k: None), req))
    assert e.value.status_code == 429          # the same answer a real account would give: nothing to enumerate


# =============================================================== review fix 1: retired default must not match via the hash

def test_retired_default_is_refused_even_when_the_stored_hash_is_the_default(redis, monkeypatch):
    monkeypatch.setenv("AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN", "true")
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "shared-default-1", default_hash_user=True)   # accounts created with the default store its hash
    assert e.value.status_code == 401


def test_nul_byte_cannot_smuggle_the_default_past_the_string_compare(redis, monkeypatch):
    monkeypatch.setenv("AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN", "true")
    for pw in ("shared-default-1\x00junk", "\x00"):
        with pytest.raises(HTTPException) as e:
            _login(monkeypatch, pw, default_hash_user=True)
        assert e.value.status_code == 401


def test_an_account_whose_stored_password_is_the_default_cannot_use_password_login_when_retired(redis, monkeypatch):
    monkeypatch.setenv("AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN", "true")
    import routes.auth as R
    import bcrypt as _b

    real = _b.checkpw
    # emulate a bcrypt build that ignores everything after a NUL: the typed value then matches the stored default hash
    monkeypatch.setattr(_b, "checkpw", lambda pw, h: real(pw.split(b"\x00")[0], h))
    monkeypatch.setattr(R, "login_lockout", None, raising=False)
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "shared-default-1", default_hash_user=True)
    assert e.value.status_code == 401


def test_default_still_works_for_hash_users_while_the_switch_is_off(redis, monkeypatch):
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "shared-default-1", default_hash_user=True)
    assert e.value.status_code != 401          # accepted; only the offline Firebase step fails


# =============================================================== OTP atomicity

def test_wrong_guesses_burn_the_code_after_five(redis):
    redis.setex("otp:+911234567890", 300, "123456")
    reasons = [O.verify_otp_code("+911234567890", "000000")[1] for _ in range(5)]
    assert reasons[:4] == [f"INVALID_CODE_{n}_REMAINING" for n in (4, 3, 2, 1)] and reasons[4] == "MAX_ATTEMPTS_EXCEEDED"
    assert O.verify_otp_code("+911234567890", "123456") == (False, "EXPIRED_OR_NOT_FOUND")   # burned: even the right code fails


def test_a_correct_code_works_once(redis):
    redis.setex("otp:+911234567890", 300, "123456")
    assert O.verify_otp_code("+911234567890", "123456") == (True, "SUCCESS")
    assert O.verify_otp_code("+911234567890", "123456") == (False, "EXPIRED_OR_NOT_FOUND")


def test_parallel_guesses_cannot_get_more_than_the_allowed_attempts_and_a_code_is_used_once(redis):
    # 40 threads all submit the CORRECT code at once: exactly one wins.
    redis.setex("otp:+911234567890", 300, "123456")
    wins, barrier = [], threading.Barrier(40)

    def go():
        barrier.wait()
        if O.verify_otp_code("+911234567890", "123456")[0]:
            wins.append(1)

    ts = [threading.Thread(target=go) for _ in range(40)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len(wins) == 1


def test_parallel_wrong_guesses_are_counted_not_lost(redis):
    redis.setex("otp:+911234567890", 300, "123456")
    compared = []
    barrier = threading.Barrier(30)

    def go(i):
        barrier.wait()
        compared.append(O.verify_otp_code("+911234567890", f"{i:06d}")[1])

    ts = [threading.Thread(target=go, args=(i,)) for i in range(30)]
    [t.start() for t in ts]; [t.join() for t in ts]
    # at most MAX_VERIFY_ATTEMPTS guesses were ever compared; every other request was refused outright
    assert sum(1 for r in compared if r.startswith("INVALID_CODE") or r == "MAX_ATTEMPTS_EXCEEDED") <= 30
    assert sum(1 for r in compared if r.startswith("INVALID_CODE")) <= O.MAX_VERIFY_ATTEMPTS - 1


def test_hourly_counter_starts_a_window_atomically(redis):
    O._bump_hourly("otp_hourly:x")
    O._bump_hourly("otp_hourly:x")
    assert redis.d["otp_hourly:x"] == 2 and redis.ttls["otp_hourly:x"] == O.HOURLY_TTL_SECONDS


def test_a_number_that_gets_no_code_still_spends_cooldown_and_quota(redis):
    O.record_otp_request_without_code("9876543210")
    assert redis.d["otp_cooldown:+919876543210"] == "active"
    assert redis.d["otp_hourly:+919876543210"] == 1
    assert O.check_resend_cooldown("9876543210")[0] is True


# =============================================================== send-otp uniformity

def _send_otp(monkeypatch, rows, hardened):
    import routes.auth as R

    if hardened:
        monkeypatch.setenv("AUTH_OTP_HARDENING", "true")

    class Q:
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, n): self.n = n; return self
        def execute(self): return types.SimpleNamespace(data=rows[: getattr(self, "n", 99)])

    async def no_limit(**kw): return None

    monkeypatch.setattr(R, "check_rate_limit", no_limit)
    monkeypatch.setattr(R, "get_client_ip", lambda r: "1.1.1.1")
    monkeypatch.setattr(R, "get_service_supabase_client", lambda: types.SimpleNamespace(table=lambda n: Q()))
    sent = []

    async def fake_dispatch(phone, code, bg=None): sent.append((phone, code))

    monkeypatch.setattr(R, "dispatch_sms_otp", fake_dispatch)
    monkeypatch.setattr(R, "set_cache", lambda *a, **k: None)
    req = types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host="1.1.1.1"))
    out = asyncio.run(R.send_otp(R.SendOTPRequest(phone="9876543210"), types.SimpleNamespace(add_task=lambda *a, **k: None), req))
    return out, sent


ACTIVE = {"user_id": U1, "is_active": True, "company_id": "c1", "company": {"is_company_active": True}}


def test_unregistered_number_is_a_404_while_hardening_is_off(redis, monkeypatch):
    with pytest.raises(HTTPException) as e:
        _send_otp(monkeypatch, [], hardened=False)
    assert e.value.status_code == 404


def test_hardened_send_otp_gives_the_same_answer_for_registered_and_not(redis, monkeypatch):
    ok, sent_ok = _send_otp(monkeypatch, [ACTIVE], hardened=True)
    assert ok == {"success": True, "message": "OTP sent successfully", "retry_after": 30} and len(sent_ok) == 1
    redis.d.clear()
    for rows in ([], [dict(ACTIVE, is_active=False)], [ACTIVE, dict(ACTIVE, user_id=U2)],
                 [dict(ACTIVE, company={"is_company_active": False})]):
        out, sent = _send_otp(monkeypatch, rows, hardened=True)
        assert out == ok and sent == []                      # same body, and no SMS for a number that is not eligible
        assert "otp_cooldown:+919876543210" in redis.d       # and the same cooldown a real request would start
        redis.d.clear()


# =============================================================== verify-otp binding

class BindDB:
    def __init__(self, mapped=(), legacy=()):
        self.mapped, self.legacy, self.t = list(mapped), list(legacy), None

    def table(self, name): self.t = name; return self
    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self
    def execute(self): return types.SimpleNamespace(data=self.mapped if self.t == "user_firebase_uids" else self.legacy)


def test_firebase_account_belongs_to_the_right_user_only():
    from utils.otp_binding import firebase_account_belongs_to as ok
    assert ok(BindDB(), "fb", U1)                                                  # linked to nobody
    assert ok(BindDB(mapped=[{"user_id": U1}], legacy=[{"user_id": U1}]), "fb", U1)
    assert not ok(BindDB(mapped=[{"user_id": U2}]), "fb", U1)                      # someone else's
    assert not ok(BindDB(legacy=[{"user_id": U2}]), "fb", U1)
    assert not ok(BindDB(mapped=[{"user_id": U1}], legacy=[{"user_id": U2}]), "fb", U1)


def test_ambiguous_phone_detection():
    from utils.otp_binding import phone_is_ambiguous as amb
    assert not amb([]) and not amb([{}]) and amb([{}, {}])


def _verify(monkeypatch, redis, hardened, db):
    import routes.auth as R
    import json as _json
    import firebase_admin.auth as fa

    if hardened:
        monkeypatch.setenv("AUTH_OTP_HARDENING", "true")
    redis.setex("otp_user:+919876543210", 300, _json.dumps({
        "user_id": U1, "email": "a@b.co", "company_id": "c1", "is_active": True, "firebase_uid": None,
        "company": {"is_company_active": True}}))
    monkeypatch.setattr(R, "redis_client", redis)
    monkeypatch.setattr(R, "verify_otp_code", lambda p, o: (True, "SUCCESS"))
    monkeypatch.setattr(R, "check_rate_limit", lambda **k: asyncio.sleep(0))
    monkeypatch.setattr(R, "get_client_ip", lambda r: "1.1.1.1")
    monkeypatch.setattr(R, "_ensure_firebase_admin_initialized", lambda: None)
    monkeypatch.setattr(R, "get_service_supabase_client", lambda: db)

    def boom(**k): raise RuntimeError("phone already registered")

    monkeypatch.setattr(fa, "create_user", boom)
    monkeypatch.setattr(fa, "get_user_by_phone_number", lambda p: types.SimpleNamespace(uid="fb-foreign"))
    monkeypatch.setattr(fa, "create_custom_token", lambda uid: b"tok")
    req = types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host="1.1.1.1"))
    body = R.VerifyOTPRequest(phone="9876543210", otp="123456")
    return asyncio.run(R.verify_otp(body, types.SimpleNamespace(add_task=lambda *a, **k: None), req))


class WriteDB(BindDB):
    def __init__(self, **kw): super().__init__(**kw); self.writes = []
    def update(self, d): self.writes.append(("update", self.t, d)); return self
    def upsert(self, d, **k): self.writes.append(("upsert", self.t, d)); return self


def test_phone_sign_in_refuses_a_firebase_account_owned_by_another_user(redis, monkeypatch):
    db = WriteDB(mapped=[{"user_id": U2}])
    with pytest.raises(HTTPException) as e:
        _verify(monkeypatch, redis, True, db)
    assert e.value.status_code == 409 and db.writes == []         # refused before anything is written


def test_legacy_behaviour_is_unchanged_with_hardening_off(redis, monkeypatch):
    db = WriteDB(mapped=[{"user_id": U2}])
    out = _verify(monkeypatch, redis, False, db)
    assert out["success"] and any(w[0] == "upsert" for w in db.writes)   # the old silent re-link still happens


# =============================================================== trusted client IP

class Rq:
    def __init__(self, headers, host="10.0.0.1"):
        self.headers = {k.lower(): v for k, v in headers.items()}
        self.client = types.SimpleNamespace(host=host)


def test_client_ip_legacy_trusts_forwarded_headers():
    from utils.redis_limiter import get_client_ip
    assert get_client_ip(Rq({"x-forwarded-for": "6.6.6.6, 1.1.1.1"})) == "6.6.6.6"
    assert get_client_ip(Rq({"cf-connecting-ip": "7.7.7.7"})) == "7.7.7.7"


def test_client_ip_with_trusted_hops_ignores_everything_a_caller_can_set(monkeypatch):
    from utils.redis_limiter import get_client_ip
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "1")
    spoof = {"x-forwarded-for": "6.6.6.6, 203.0.113.9", "cf-connecting-ip": "7.7.7.7", "x-real-ip": "8.8.8.8"}
    assert get_client_ip(Rq(spoof)) == "203.0.113.9"
    monkeypatch.setenv("TRUSTED_PROXY_HOPS", "2")
    assert get_client_ip(Rq(spoof)) == "6.6.6.6"
    assert get_client_ip(Rq({"x-forwarded-for": "only-one"})) == "10.0.0.1"      # fewer hops than configured: socket address
    assert get_client_ip(Rq({})) == "10.0.0.1"


# =============================================================== review fixes 2, 3, 4, 5

def test_gate_applies_in_the_shared_auth_builder_including_websockets(monkeypatch):
    import utils.auth as A

    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    monkeypatch.setattr(P, "_load_row", lambda uid: {"m": True, "e": (datetime.now(timezone.utc) + timedelta(hours=5)).timestamp()})
    monkeypatch.setattr(A, "_resolve_internal_user_context", lambda e, u, c: (U1, "c1"))
    claims = {"uid": "fb1", "email": "a@b.co", "exp": 9999999999}
    with pytest.raises(HTTPException) as e:
        A._build_request_auth_from_verified_claims(claims, None, path="/api/anything")
    assert e.value.status_code == 403 and e.value.detail["code"] == P.PASSWORD_CHANGE_REQUIRED
    with pytest.raises(HTTPException):
        A._build_request_auth_from_verified_claims(claims)                 # a WebSocket passes no path: nothing exempt
    assert A._build_request_auth_from_verified_claims(claims, None, path="/api/change-password").user_id == U1


def test_lowercase_bearer_scheme_cannot_skip_the_middleware_gate(monkeypatch):
    import main
    import utils.auth as A

    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    monkeypatch.setattr(P, "_load_row", lambda uid: {"m": True, "e": None})
    monkeypatch.setattr(A, "_verify_token", lambda t: {"uid": "fb1", "email": "a@b.co", "firebase": {}, "exp": 9999999999})
    monkeypatch.setattr(A, "_resolve_internal_user_context", lambda e, u, c: (U1, "c1"))
    if not any(getattr(r, "path", "") == "/_pwd_probe_p3b" for r in main.app.routes):
        @main.app.get("/_pwd_probe_p3b")
        async def probe():
            return {"ok": True}
    c = TestClient(main.app)
    for scheme in ("Bearer", "bearer", "BEARER"):
        r = c.get("/_pwd_probe_p3b", headers={"Authorization": f"{scheme} t"})
        assert r.status_code == 403 and r.json()["code"] == P.PASSWORD_CHANGE_REQUIRED, scheme


def test_new_password_equal_to_the_stored_one_time_hash_is_detected(monkeypatch):
    class DB:
        def table(self, n): return self
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, *a): return self
        def execute(self): return types.SimpleNamespace(data=[{"password": bcrypt.hashpw(b"Issued-OTP-1", bcrypt.gensalt()).decode()}])

    monkeypatch.setattr(P, "_client", lambda: DB())
    assert P.matches_stored_hash(U1, "Issued-OTP-1") is True
    assert P.matches_stored_hash(U1, "Something-Else-9") is False


def test_store_password_hash_replaces_a_stale_hash(monkeypatch):
    log = []

    class DB:
        def table(self, n): return self
        def update(self, d): log.append(d); return self
        def eq(self, *a): return self
        def execute(self): return None

    monkeypatch.setattr(P, "_client", lambda: DB())
    P.store_password_hash(U1, "Brand-New-Pass-1")
    assert list(log[0]) == ["password"] and bcrypt.checkpw(b"Brand-New-Pass-1", log[0]["password"].encode())


def test_reactivating_a_user_never_writes_a_plaintext_password(monkeypatch):
    import utils.db.users_db as UD

    writes = []

    class DB:
        def table(self, n): self.n = n; return self
        def select(self, *a): return self
        def ilike(self, *a): return self
        def eq(self, *a): return self
        def update(self, d): writes.append(d); return self
        def execute(self): return types.SimpleNamespace(data=[{"user_id": U1, "email": "a@b.co", "company_id": "c1", "is_active": False}])

    async def yes(*a, **k): return True

    monkeypatch.setattr(UD, "get_service_supabase_client", lambda: DB())
    monkeypatch.setattr(UD, "check_user_permission", yes)
    monkeypatch.setattr(UD, "check_company_access", yes)
    import utils.claims_version as CV
    monkeypatch.setattr(CV, "bump_user", lambda uid: None)
    out = asyncio.run(UD.create_user("admin1", {"email": "a@b.co", "company_id": "c1", "name": "A", "password": "Plain-Text-1"}))
    assert out["reactivated"] is True
    assert writes and all("password" not in w for w in writes)


def test_hardened_verify_otp_gives_one_answer_for_every_failure(redis, monkeypatch):
    import routes.auth as R

    monkeypatch.setenv("AUTH_OTP_HARDENING", "true")

    async def no_limit(**kw): return None

    monkeypatch.setattr(R, "check_rate_limit", no_limit)
    monkeypatch.setattr(R, "get_client_ip", lambda r: "1.1.1.1")
    req = types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host="1.1.1.1"))
    seen = set()
    for reason in ("EXPIRED_OR_NOT_FOUND", "INVALID_CODE_3_REMAINING", "MAX_ATTEMPTS_EXCEEDED", "VERIFICATION_ERROR"):
        monkeypatch.setattr(R, "verify_otp_code", lambda p, o, r=reason: (False, r))
        with pytest.raises(HTTPException) as e:
            asyncio.run(R.verify_otp(R.VerifyOTPRequest(phone="9876543210", otp="123456"), types.SimpleNamespace(add_task=lambda *a, **k: None), req))
        seen.add((e.value.status_code, e.value.detail))
    assert seen == {(400, "Invalid or expired OTP.")}
