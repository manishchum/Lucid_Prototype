"""Phase 2 (part 3): developer act-as sessions, strict-mode header removal, hard rules."""
import asyncio
import json
import time

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from utils import act_as
from utils import auth as A
from utils import claims_version as cvmod


def run(c):
    return asyncio.run(c)


class FakeRedis:
    def __init__(self):
        self.d = {}

    def get(self, k): return self.d.get(k)
    def setex(self, k, ttl, v): self.d[k] = v
    def delete(self, k): self.d.pop(k, None)
    def mget(self, keys): return [self.d.get(k) for k in keys]
    def incr(self, k): self.d[k] = str(int(self.d.get(k, 0)) + 1)


@pytest.fixture(autouse=True)
def redis(monkeypatch):
    r = FakeRedis()
    monkeypatch.setattr(act_as, "_redis", lambda: r)
    monkeypatch.setattr(cvmod, "_redis", lambda: r)
    monkeypatch.delenv("AUTH_STRICT_IDENTITY", raising=False)
    monkeypatch.delenv("AUTH_REQUIRE_MFA_FOR_ACT_AS", raising=False)
    from utils.supabase_client import clear_current_user_context

    clear_current_user_context()  # legacy paths set a ContextVar in the test thread; do not leak it between tests
    yield r
    clear_current_user_context()


def ctx(user="dev1", company="home", source="firebase", claims=None):
    return A.RequestAuth(user_id=user, email="d@x.io", source=source, claims=claims or {}, company_id=company)


# ---------- platform user = exactly DEVELOPER ----------

class Rows:
    def __init__(self, rows): self.rows = rows
    def table(self, *_): return self
    def select(self, *_): return self
    def eq(self, *_): return self
    def limit(self, *_): return self
    def execute(self):
        class R: pass
        r = R(); r.data = self.rows; return r


def _platform(monkeypatch, rows):
    import utils.auth_bridge as AB
    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: Rows(rows))
    import uuid
    return run(act_as.is_platform_user("u-" + uuid.uuid4().hex))  # unique id: results are cached per user


def test_only_the_exact_developer_role_is_platform(monkeypatch):
    assert _platform(monkeypatch, [{"is_active": True, "role": {"name": "DEVELOPER"}}])
    assert _platform(monkeypatch, [{"is_active": None, "role": {"name": "developer"}}])  # NULL is_active = active
    assert not _platform(monkeypatch, [{"is_active": True, "role": {"name": "developer_support"}}])
    assert not _platform(monkeypatch, [{"is_active": True, "role": {"name": "Sub-Admin"}}])
    assert not _platform(monkeypatch, [{"is_active": False, "role": {"name": "DEVELOPER"}}])
    assert not _platform(monkeypatch, [])


def test_platform_check_fails_closed_on_errors(monkeypatch):
    import utils.auth_bridge as AB

    def boom():
        raise RuntimeError("db")

    monkeypatch.setattr(AB, "get_service_supabase_client", boom)
    assert run(act_as.is_platform_user("u-x")) is False


# ---------- endpoints ----------

@pytest.fixture
def client(monkeypatch):
    from routes import act_as as route

    audit = []

    async def fake_audit(**kw):
        audit.append(kw)

    monkeypatch.setattr(route, "log_audit_event", fake_audit)
    import utils.auth_bridge as AB
    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: Rows([{"company_id": "c-target", "name": "Target Co"}]))

    holder = {"auth": ctx()}
    app = FastAPI()
    app.include_router(route.router)
    app.dependency_overrides[route.get_request_auth_required] = lambda: holder["auth"]
    c = TestClient(app)
    c.holder, c.audit = holder, audit
    return c


def as_platform(monkeypatch, yes=True):
    async def fake(uid):
        return yes

    monkeypatch.setattr(act_as, "is_platform_user", fake)


def test_non_developer_cannot_start_a_session(client, monkeypatch):
    as_platform(monkeypatch, False)
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 403
    assert act_as.get_active_session("dev1") is None


def test_worker_and_header_identities_cannot_act_as(client, monkeypatch):
    as_platform(monkeypatch, True)
    client.holder["auth"] = ctx(source="internal-worker")
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 403


def test_start_session_audits_and_alerts_and_expires_in_an_hour(client, monkeypatch, caplog):
    as_platform(monkeypatch, True)
    with caplog.at_level("WARNING"):
        r = client.post("/api/auth/act-as", json={"company_id": "c-target", "role": "Super-Admin", "reason": "ticket 42"})
    assert r.status_code == 200, r.text
    data = r.json()["data"]
    assert data["company_id"] == "c-target" and data["role"] == "super_admin"
    assert 3590 < data["expires_at"] - data["started_at"] <= 3600
    assert act_as.get_active_session("dev1")["company_id"] == "c-target"
    assert client.audit[-1]["action"] == "ACT_AS_STARTED" and client.audit[-1]["details"]["reason"] == "ticket 42"
    assert any("[ACT-AS][ALERT]" in m for m in caplog.messages)


def test_role_company_and_chaining_rules(client, monkeypatch):
    as_platform(monkeypatch, True)
    assert client.post("/api/auth/act-as", json={"company_id": "c-target", "role": "developer"}).status_code == 400
    assert client.post("/api/auth/act-as", json={"company_id": "c-target", "role": "root"}).status_code == 400
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 200
    # a session cannot create another one, and cannot be silently replaced
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 409


def test_unknown_company_is_404(client, monkeypatch):
    import utils.auth_bridge as AB
    as_platform(monkeypatch, True)
    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: Rows([]))
    assert client.post("/api/auth/act-as", json={"company_id": "nope"}).status_code == 404


def test_mfa_is_required_when_enabled(client, monkeypatch):
    as_platform(monkeypatch, True)
    monkeypatch.setenv("AUTH_REQUIRE_MFA_FOR_ACT_AS", "true")
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 403
    client.holder["auth"] = ctx(claims={"firebase": {"sign_in_second_factor": "totp"}})
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 200


def test_get_and_end_session(client, monkeypatch):
    as_platform(monkeypatch, True)
    assert client.get("/api/auth/act-as").json()["data"] is None
    client.post("/api/auth/act-as", json={"company_id": "c-target"})
    assert client.get("/api/auth/act-as").json()["data"]["company_id"] == "c-target"
    assert client.delete("/api/auth/act-as").status_code == 200
    assert act_as.get_active_session("dev1") is None
    assert client.audit[-1]["action"] == "ACT_AS_ENDED"
    assert client.post("/api/auth/act-as", json={"company_id": "c-target"}).status_code == 200  # re-openable at will


def test_expired_session_is_not_active(redis):
    s = act_as.start_session("dev1", "c1", "admin")
    s["expires_at"] = time.time() - 1
    redis.d["lucid:actas:dev1"] = json.dumps(s)
    assert act_as.get_active_session("dev1") is None


# ---------- act-as replaces the X-Company-ID override ----------

class Req:
    def __init__(self, path_params=None): self.path_params = path_params or {}


def _eff(monkeypatch, auth, header=None, path=None, developer=True, platform=True):
    import utils.db.permissions as P

    async def perm(uid, role):
        return developer

    monkeypatch.setattr(P, "check_user_permission", perm)
    as_platform(monkeypatch, platform)
    return run(A.get_effective_company_id(Req({"company_id": path} if path else {}), x_company_id=header, auth_ctx=auth))


def test_session_company_is_the_effective_company_without_any_header(monkeypatch):
    act_as.start_session("dev1", "c-target", "admin")
    assert _eff(monkeypatch, ctx()) == "c-target"


def test_legacy_header_override_still_works_when_not_strict(monkeypatch):
    assert _eff(monkeypatch, ctx(), header="c-other") == "c-other"  # unchanged until strict mode


def test_strict_developer_needs_a_session_for_the_requested_company(monkeypatch):
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    with pytest.raises(HTTPException) as e:
        _eff(monkeypatch, ctx(), header="c-other")
    assert e.value.status_code == 403
    act_as.start_session("dev1", "c-other", "admin")
    assert _eff(monkeypatch, ctx(), header="c-other") == "c-other"
    with pytest.raises(HTTPException):
        _eff(monkeypatch, ctx(), header="c-third")  # the session is for ONE company


def test_forged_override_by_a_non_developer_stays_in_the_home_company(monkeypatch):
    assert _eff(monkeypatch, ctx(user="u9"), header="c-other", developer=False, platform=False) == "home"


def test_revoked_developer_loses_an_existing_session(monkeypatch):
    act_as.start_session("dev1", "c-target", "admin")
    assert _eff(monkeypatch, ctx(), developer=False, platform=False) == "home"


# ---------- check_company_access in strict mode ----------

def _access(monkeypatch, user, company, home="home", platform=True):
    import utils.db.permissions as P

    monkeypatch.setattr(P, "get_service_supabase_client", lambda: Rows({"company_id": home}))
    monkeypatch.setattr(P, "_resolve_user_id_for_permissions", lambda c, u: u)
    monkeypatch.setattr(P, "get_cache", lambda k: None)
    monkeypatch.setattr(P, "set_cache", lambda *a, **k: None)
    as_platform(monkeypatch, platform)
    return run(P.check_company_access(user, company))


class MaybeSingle(Rows):
    def maybe_single(self): return self


def test_strict_access_own_company_yes_other_company_no_even_for_developers(monkeypatch):
    import utils.db.permissions as P

    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    monkeypatch.setattr(P, "get_service_supabase_client", lambda: MaybeSingle({"company_id": "home"}))
    monkeypatch.setattr(P, "_resolve_user_id_for_permissions", lambda c, u: u)
    monkeypatch.setattr(P, "get_cache", lambda k: None)
    monkeypatch.setattr(P, "set_cache", lambda *a, **k: None)
    as_platform(monkeypatch, True)
    assert run(P.check_company_access("dev1", "home")) is True
    assert run(P.check_company_access("dev1", "c-other")) is False       # no standing bypass
    act_as.start_session("dev1", "c-other", "admin")
    assert run(P.check_company_access("dev1", "c-other")) is True        # only with a session for that company
    assert run(P.check_company_access("dev1", "c-third")) is False


# ---------- hard rules ----------

def test_only_platform_users_can_grant_the_developer_role(monkeypatch):
    as_platform(monkeypatch, False)
    for name, level in (("DEVELOPER", None), ("developer", 6), ("Custom", 6)):
        with pytest.raises(HTTPException) as e:
            run(act_as.assert_may_grant_role(ctx(user="admin1"), name, level))
        assert e.value.status_code == 403
    run(act_as.assert_may_grant_role(ctx(user="admin1"), "ADMIN", 3))        # other roles are not this rule's business
    as_platform(monkeypatch, True)
    run(act_as.assert_may_grant_role(ctx(), "DEVELOPER", 6))


def test_credentials_are_off_limits_during_a_session():
    act_as.forbid_under_act_as(ctx())  # no session: fine
    act_as.start_session("dev1", "c-target", "admin")
    with pytest.raises(HTTPException) as e:
        act_as.forbid_under_act_as(ctx())
    assert e.value.status_code == 403


def test_password_hash_is_never_returned():
    from utils.db.users_db import _strip_secrets

    assert _strip_secrets({"user_id": "u", "password": "$2b$..."}) == {"user_id": "u"}
    assert _strip_secrets([{"password": "x", "email": "e"}]) == [{"email": "e"}]


# ---------- audit records the act-as context ----------

def test_audit_rows_during_a_session_carry_the_acting_as_context(monkeypatch):
    import utils.audit_logger as AL

    inserted = []

    class Cap:
        def table(self, *_): return self
        def insert(self, rec): inserted.append(rec); return self
        def execute(self): return None

    monkeypatch.setattr(AL, "get_service_supabase_client", lambda: Cap())
    act_as.start_session("dev1", "c-target", "manager")
    run(AL.log_audit_event(action="USER_UPDATED", target_type="user", auth_ctx=ctx()))
    rec = inserted[-1]
    assert rec["actor_id"] == "dev1"
    assert rec["details"]["acting_as"]["company_id"] == "c-target" and rec["details"]["acting_as"]["effective_role"] == "manager"


# ---------- strict mode removes header trust ----------

def test_optional_auth_ignores_a_bare_x_user_id_in_strict_mode(monkeypatch):
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    out = A.get_request_auth_optional(request=None, authorization=None, x_user_id="11111111-1111-1111-1111-111111111111")
    assert out.user_id is None and out.source == "anonymous"


def test_optional_auth_still_accepts_it_when_not_strict(monkeypatch):
    out = A.get_request_auth_optional(request=None, authorization=None, x_user_id="11111111-1111-1111-1111-111111111111")
    assert out.source == "legacy-x-user-id"


def _probe_client():
    import main
    from utils.supabase_client import get_current_user_context

    if not any(getattr(r, "path", "") == "/_ctx_probe_p2" for r in main.app.routes):
        @main.app.get("/_ctx_probe_p2")
        async def probe():
            c = get_current_user_context()
            return {"user": c.user_id if c else None, "company": c.company_id if c else None}
    return TestClient(main.app)


def test_middleware_header_identity_depends_on_strict_mode(monkeypatch):
    c = _probe_client()
    hdr = {"X-User-ID": "11111111-1111-1111-1111-111111111111", "X-Company-ID": "22222222-2222-2222-2222-222222222222"}
    assert c.get("/_ctx_probe_p2", headers=hdr).json()["user"] == "11111111-1111-1111-1111-111111111111"  # legacy
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert c.get("/_ctx_probe_p2", headers=hdr).json() == {"user": None, "company": None}                  # strict


# ---------- the hard rule is actually wired into the credential endpoints ----------

def _guarded(router, method, suffix):
    from utils.act_as import forbid_credentials_under_act_as as guard

    routes = [r for r in router.routes if method in getattr(r, "methods", set()) and getattr(r, "path", "").endswith(suffix)]
    assert routes, (method, suffix)
    return all(guard in [d.call for d in r.dependant.dependencies] for r in routes)


def test_credential_endpoints_carry_the_act_as_guard():
    import routes.connectors as c, routes.google_drive as g, routes.users as u

    assert _guarded(c.router, "GET", "/auth-url") and _guarded(c.router, "POST", "/disconnect")
    assert _guarded(g.router, "GET", "/auth-url") and _guarded(g.router, "POST", "/disconnect")
    assert _guarded(u.router, "POST", "/resend-welcome-email")


def test_the_guard_blocks_only_developers_with_a_session():
    from utils.act_as import forbid_credentials_under_act_as as guard

    class Rq:
        def __init__(self, a): self.state = type("S", (), {"auth_ctx": a})()

    guard(Rq(None))                       # provider redirect / webhook: no identity, passes
    guard(Rq(ctx()))                      # signed in, no session: passes
    act_as.start_session("dev1", "c-target", "admin")
    with pytest.raises(HTTPException) as e:
        guard(Rq(ctx()))
    assert e.value.status_code == 403
    guard(Rq(ctx(user="someone-else")))   # other people are unaffected


def test_creating_any_user_is_blocked_during_a_session_even_without_a_password():
    import routes.users as u
    from utils.act_as import forbid_credentials_under_act_as as guard

    # creation always issues credentials (a default password is set and emailed), so the guard is route-level
    route = [r for r in u.router.routes if getattr(r, "path", "").endswith("/users/") and "POST" in r.methods]
    assert route and guard in [d.call for d in route[0].dependant.dependencies]


def test_existing_firebase_accounts_never_get_their_password_overwritten(monkeypatch):
    import firebase_admin.auth as fa
    import utils.firebase_provisioning as fp

    updates = []
    monkeypatch.setattr(fp, "_ensure_firebase_admin_initialized", lambda: None)
    monkeypatch.setattr(fa, "get_user_by_email", lambda e: type("U", (), {"uid": "fb-existing"})())
    monkeypatch.setattr(fa, "update_user", lambda *a, **k: updates.append((a, k)))
    assert fp.ensure_firebase_user("victim@other.io", "V", "attacker-chosen-pw") == "fb-existing"
    assert updates == []   # the account's password is untouched


class _ProvQ:
    def __init__(self, mapped=None, legacy=None):
        self.mapped, self.legacy, self.upserts, self.n = mapped or [], legacy or [], [], None

    def table(self, n): self.n = n; return self
    def select(self, *_): return self
    def eq(self, *_): return self
    def limit(self, *_): return self
    def update(self, *_): return self
    def upsert(self, *a, **k): self.upserts.append(a); return self

    def execute(self):
        r = type("R", (), {})()
        r.data = self.mapped if self.n == "user_firebase_uids" else self.legacy
        return r


def _provision(monkeypatch, *, existing, mapped=None, legacy=None):
    import routes.users as u
    import utils.firebase_provisioning as fp

    q = _ProvQ(mapped, legacy)
    monkeypatch.setattr(u, "get_service_supabase_client", lambda: q)
    monkeypatch.setattr(fp, "get_existing_firebase_account", lambda email: existing)
    monkeypatch.setattr(u, "ensure_firebase_user", lambda *a, **k: (existing[0] if existing else "fb-new"))
    out = u._ensure_firebase_and_persist_uid([{"user_id": "new-user", "email": "v@x.io", "name": "V"}], None)
    return q, out


def test_an_existing_firebase_identity_is_not_rebound_to_a_different_user(monkeypatch):
    with pytest.raises(HTTPException) as e:
        _provision(monkeypatch, existing=("fb-x", True), mapped=[{"user_id": "someone-else"}])
    assert e.value.status_code == 409


def test_unverified_unlinked_firebase_account_is_never_attached_to_a_new_user(monkeypatch):
    # pre-account hijacking: an attacker registered v@x.io in advance and knows its password
    with pytest.raises(HTTPException) as e:
        _provision(monkeypatch, existing=("fb-attacker", False))
    assert e.value.status_code == 409


def test_verified_or_already_linked_accounts_and_brand_new_accounts_are_fine(monkeypatch):
    q, _ = _provision(monkeypatch, existing=("fb-v", True))                                   # verified: ok
    assert len(q.upserts) == 1
    q, _ = _provision(monkeypatch, existing=("fb-u", False), mapped=[{"user_id": "new-user"}])  # linked to THIS user
    assert len(q.upserts) == 1
    q, _ = _provision(monkeypatch, existing=("fb-l", False), legacy=[{"user_id": "new-user"}])  # legacy link to this user
    assert len(q.upserts) == 1
    q, _ = _provision(monkeypatch, existing=None)                                              # no account yet: created
    assert len(q.upserts) == 1


def test_the_guard_works_as_a_real_dependency_without_extra_parameters():
    # regression: an unannotated `request` parameter made FastAPI demand a ?request= query value (HTTP 422)
    from utils.act_as import forbid_credentials_under_act_as as guard

    app = FastAPI()

    @app.get("/cred", dependencies=[Depends(guard)])
    async def cred():
        return {"ok": True}

    c = TestClient(app)
    assert c.get("/cred").status_code == 200
    from fastapi.openapi.utils import get_openapi
    params = get_openapi(title="t", version="1", routes=app.routes)["paths"]["/cred"]["get"].get("parameters", [])
    assert params == []
