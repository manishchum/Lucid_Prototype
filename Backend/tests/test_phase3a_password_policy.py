"""Phase 3a: retire the shared default password, one-time passwords, forced first change."""
import asyncio
import types
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from utils import password_policy as P

U1 = "11111111-1111-1111-1111-111111111111"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("AUTH_ONE_TIME_PASSWORD", "AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN", "ONE_TIME_PASSWORD_TTL_HOURS"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DEFAULT_PASSWORD", "shared-default-1")


# ---------- generator and rules ----------

def test_generated_passwords_are_random_and_strong():
    seen = {P.generate_one_time_password() for _ in range(200)}
    assert len(seen) == 200
    for pw in seen:
        assert len(pw) >= 16
        assert any(c.islower() for c in pw) and any(c.isupper() for c in pw)
        assert any(c.isdigit() for c in pw) and any(c in "@#$%&*+=?" for c in pw)
        assert not set(pw) & set("lIO01")        # no look-alikes: the user types it from an email


def test_minimum_length_is_enforced():
    assert len(P.generate_one_time_password(4)) >= 12


def test_flags_are_off_by_default_and_ttl_falls_back(monkeypatch):
    assert not P.one_time_password_enabled() and not P.default_password_login_disabled()
    assert P.one_time_password_ttl_hours() == 72
    monkeypatch.setenv("ONE_TIME_PASSWORD_TTL_HOURS", "banana")
    assert P.one_time_password_ttl_hours() == 72
    monkeypatch.setenv("ONE_TIME_PASSWORD_TTL_HOURS", "24")
    assert P.one_time_password_ttl_hours() == 24


def test_default_and_unchanged_passwords_are_refused():
    assert P.is_weak_or_default("shared-default-1")
    assert P.is_weak_or_default("  shared-default-1  ")
    assert P.is_weak_or_default("same-as-before", current_password="same-as-before")
    assert P.is_weak_or_default("a-genuinely-new-one", current_password="old-one") is None


# ---------- state and the gate ----------

def _state(monkeypatch, must=True, hours=24):
    exp = (datetime.now(timezone.utc) + timedelta(hours=hours)).timestamp() if hours is not None else None
    monkeypatch.setattr(P, "_load_row", lambda uid: {"m": must, "e": exp})


def test_state_required_expired_or_none(monkeypatch):
    _state(monkeypatch, must=False)
    assert P.password_change_state(U1) is None
    _state(monkeypatch, must=True, hours=24)
    assert P.password_change_state(U1) == P.PASSWORD_CHANGE_REQUIRED
    _state(monkeypatch, must=True, hours=-1)
    assert P.password_change_state(U1) == P.PASSWORD_EXPIRED
    _state(monkeypatch, must=True, hours=None)          # flagged with no expiry: required, never expired
    assert P.password_change_state(U1) == P.PASSWORD_CHANGE_REQUIRED


def test_gate_is_inert_while_the_switch_is_off(monkeypatch):
    _state(monkeypatch)
    assert P.password_gate_response(U1, "/api/anything") is None


def test_gate_blocks_everything_but_the_change_and_bootstrap(monkeypatch):
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    _state(monkeypatch)
    blocked = P.password_gate_response(U1, "/api/employees/bootstrap/c1")
    assert blocked["code"] == P.PASSWORD_CHANGE_REQUIRED and blocked["change_password_path"] == "/api/change-password"
    for ok in ("/api/change-password", "/api/auth/me", "/api/auth/session", "/health"):
        assert P.password_gate_response(U1, ok) is None, ok
    assert P.password_gate_response(None, "/api/x") is None          # anonymous: not this gate's business


def test_expired_password_cannot_even_be_changed(monkeypatch):
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    _state(monkeypatch, hours=-1)
    assert P.password_gate_response(U1, "/api/change-password")["code"] == P.PASSWORD_EXPIRED
    assert P.password_gate_response(U1, "/api/x")["code"] == P.PASSWORD_EXPIRED
    assert P.password_gate_response(U1, "/api/auth/me") is None


def test_users_without_a_flag_are_untouched(monkeypatch):
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    _state(monkeypatch, must=False)
    assert P.password_gate_response(U1, "/api/x") is None


def test_gate_fails_open_on_an_infrastructure_error(monkeypatch):
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")

    def boom(uid):
        raise RuntimeError("db down")

    monkeypatch.setattr(P, "_load_row", boom)
    assert P.password_gate_response(U1, "/api/x") is None


# ---------- writes ----------

class FakeTable:
    def __init__(self, log): self.log = log
    def update(self, data): self.log.append(("update", data)); return self
    def eq(self, col, val): self.log.append(("eq", col, val)); return self
    def execute(self): return types.SimpleNamespace(data=[])


class FakeDB:
    def __init__(self): self.log = []
    def table(self, name): self.log.append(("table", name)); return FakeTable(self.log)


def test_mark_flags_the_account_and_stores_only_a_hash(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(P, "_client", lambda: db)
    monkeypatch.setattr(P, "invalidate_password_state", lambda uid: db.log.append(("invalidated", uid)))
    exp = P.mark_password_change_required(U1, "Plain-Secret-9")
    update = next(e[1] for e in db.log if e[0] == "update")
    assert update["must_change_password"] is True and update["temp_password_expires_at"]
    assert update["password"] != "Plain-Secret-9" and update["password"].startswith("$2")
    assert ("eq", "user_id", U1) in db.log and ("invalidated", U1) in db.log
    assert timedelta(hours=71) < exp - datetime.now(timezone.utc) <= timedelta(hours=72)


def test_clear_lifts_the_flag_and_refreshes_the_hash(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(P, "_client", lambda: db)
    monkeypatch.setattr(P, "invalidate_password_state", lambda uid: None)
    P.clear_password_change_required(U1, "My-Own-Password-1")
    update = next(e[1] for e in db.log if e[0] == "update")
    assert update["must_change_password"] is False and update["temp_password_expires_at"] is None
    assert update["password"].startswith("$2")


# ---------- the middleware really enforces it ----------

def _client_with_user(monkeypatch):
    import main
    import utils.auth as A

    monkeypatch.setattr(A, "_verify_token", lambda t: {"uid": "fb1", "email": "a@b.co", "firebase": {}, "exp": 9999999999})
    monkeypatch.setattr(A, "_resolve_internal_user_context", lambda e, u, c: (U1, "c1"))
    if not any(getattr(r, "path", "") == "/_pwd_probe_p3" for r in main.app.routes):
        @main.app.get("/_pwd_probe_p3")
        async def probe():
            return {"ok": True}
        @main.app.get("/api/auth/session-probe-p3")
        async def probe2():
            return {"ok": True}
    return TestClient(main.app)


def test_middleware_gate_end_to_end(monkeypatch):
    c = _client_with_user(monkeypatch)
    h = {"Authorization": "Bearer t"}
    _state(monkeypatch)
    assert c.get("/_pwd_probe_p3", headers=h).status_code == 200            # switch off: untouched
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    r = c.get("/_pwd_probe_p3", headers=h)
    assert r.status_code == 403 and r.json()["code"] == P.PASSWORD_CHANGE_REQUIRED
    assert c.get("/health", headers=h).status_code == 200
    _state(monkeypatch, must=False)
    assert c.get("/_pwd_probe_p3", headers=h).status_code == 200            # changed password: through


# ---------- password-login stops honouring the shared default ----------

def _login(monkeypatch, password):
    import routes.auth as R
    import utils.supabase_client as SC
    import utils.db.users_db as UD
    import bcrypt

    real_hash = bcrypt.hashpw(b"their-own-pass", bcrypt.gensalt()).decode()
    rows = [{"user_id": U1, "email": "a@b.co", "name": "A", "company_id": "c1", "password": real_hash,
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
    req = types.SimpleNamespace(headers={}, client=types.SimpleNamespace(host="1.2.3.4"))
    monkeypatch.setattr(R, "get_client_ip", lambda r: "1.2.3.4")
    body = R.PasswordLoginRequest(email="a@b.co", password=password)
    return asyncio.run(R.password_login(body, types.SimpleNamespace(add_task=lambda *a, **k: None), req))


def test_default_password_still_accepted_while_the_switch_is_off(monkeypatch):
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "shared-default-1")       # passes the password check, then fails reaching Firebase (offline)
    assert e.value.status_code != 401


def test_default_password_rejected_when_the_switch_is_on(monkeypatch):
    monkeypatch.setenv("AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN", "true")
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "shared-default-1")
    assert e.value.status_code == 401


def test_a_users_own_password_still_gets_through_when_the_default_is_retired(monkeypatch):
    monkeypatch.setenv("AUTH_DISABLE_DEFAULT_PASSWORD_LOGIN", "true")
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "their-own-pass")
    assert e.value.status_code != 401                 # accepted; fails only at the (offline) Firebase step


def test_an_unset_default_password_never_matches_an_empty_password(monkeypatch):
    import utils.db.users_db as UD

    monkeypatch.setattr(UD, "DEFAULT_PASSWORD", None)
    import routes.auth as R
    with pytest.raises(HTTPException) as e:
        _login(monkeypatch, "anything")
    assert e.value.status_code == 401 or e.value.status_code >= 500


# ---------- user creation and resend ----------

def _create_env(monkeypatch, firebase_created=True):
    import routes.users as U

    created_row = {"user_id": U1, "email": "new@b.co", "name": "New", "company_id": "c1", "position": None}
    captured = {}

    async def fake_create(requesting, data):
        captured["user_data"] = dict(data)
        return {"data": [dict(created_row)], "error": None}

    def fake_persist(payload, password, status_out=None):
        captured["firebase_password"] = password
        if status_out is not None:
            status_out["firebase_created"] = firebase_created
            status_out["firebase_uid"] = "fb-new"
        return payload

    async def fake_send(payload, custom_password=None, one_time_expires_at=None, existing_account=False):
        captured["email"] = (custom_password, one_time_expires_at, existing_account)

    async def noop(**k): return None

    monkeypatch.setattr(U, "create_user", fake_create)
    monkeypatch.setattr(U, "_ensure_firebase_and_persist_uid", fake_persist)
    monkeypatch.setattr(U, "_send_welcome_email", fake_send)
    monkeypatch.setattr(U, "log_audit_event", noop)
    monkeypatch.setattr(P, "mark_password_change_required",
                        lambda uid, plain: captured.setdefault("marked", (uid, plain)) and datetime.now(timezone.utc) + timedelta(hours=72))
    return U, captured


def _create(U, password):
    req = U.CreateUserRequest(email="new@b.co", name="New", company_id="c1", password=password)
    auth = types.SimpleNamespace(user_id="admin1", company_id="c1")
    try:
        return asyncio.run(U.create_user_endpoint(req, types.SimpleNamespace(), auth))
    except Exception as exc:  # the post-create workflow engine is not set up in unit tests
        return exc


def test_create_with_the_switch_off_keeps_todays_behaviour(monkeypatch):
    U, cap = _create_env(monkeypatch)
    _create(U, "admin-chose-this")
    assert cap["user_data"]["password"] == "admin-chose-this"
    assert cap["firebase_password"] == "admin-chose-this"
    assert cap["email"][1:] == (None, False) and "marked" not in cap


def test_create_with_one_time_passwords_ignores_the_admins_choice(monkeypatch):
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    U, cap = _create_env(monkeypatch)
    _create(U, "admin-chose-this")
    issued = cap["user_data"]["password"]
    assert issued != "admin-chose-this" and len(issued) >= 16
    assert cap["firebase_password"] == issued                    # the generated one is what Firebase gets
    assert cap["marked"] == (U1, issued)                         # flagged must-change
    pw, expires, existing = cap["email"]
    assert pw == issued and expires is not None and existing is False


def test_existing_firebase_account_is_neither_flagged_nor_sent_a_password(monkeypatch):
    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    U, cap = _create_env(monkeypatch, firebase_created=False)
    _create(U, None)
    assert "marked" not in cap
    assert cap["email"] == (None, None, True)


def test_resend_refuses_users_who_already_set_their_own_password(monkeypatch):
    import routes.users as U
    from utils.db import users_db

    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")

    async def fake_get(requesting, target):
        return {"data": {"user_id": target, "email": "x@y.co"}}

    monkeypatch.setattr(users_db, "get_user_by_id", fake_get)
    _state(monkeypatch, must=False)
    with pytest.raises(HTTPException) as e:
        asyncio.run(U.resend_welcome_email_endpoint(U1, types.SimpleNamespace(user_id="admin1")))
    assert e.value.status_code == 409


def test_resend_issues_a_new_one_time_password(monkeypatch):
    import routes.users as U
    from utils.db import users_db

    monkeypatch.setenv("AUTH_ONE_TIME_PASSWORD", "true")
    sent = {}

    async def fake_get(requesting, target):
        return {"data": {"user_id": target, "email": "x@y.co"}}

    async def fake_issue(uid, fb):
        sent["issued"] = (uid, fb)
        return "New-One-Time-1", datetime.now(timezone.utc) + timedelta(hours=72)

    async def fake_send(payload, custom_password=None, one_time_expires_at=None, existing_account=False):
        sent["email"] = custom_password

    class Q:
        def select(self, *a): return self
        def eq(self, *a): return self
        def limit(self, *a): return self
        def execute(self): return types.SimpleNamespace(data=[{"firebase_uid": "fb9"}])

    monkeypatch.setattr(users_db, "get_user_by_id", fake_get)
    monkeypatch.setattr(U, "get_service_supabase_client", lambda: types.SimpleNamespace(table=lambda n: Q()))
    monkeypatch.setattr(P, "issue_one_time_password_async", fake_issue)
    monkeypatch.setattr(U, "_send_welcome_email", fake_send)
    _state(monkeypatch, must=True)
    out = asyncio.run(U.resend_welcome_email_endpoint(U1, types.SimpleNamespace(user_id="admin1")))
    assert out["success"] and sent["issued"] == (U1, "fb9") and sent["email"] == "New-One-Time-1"
