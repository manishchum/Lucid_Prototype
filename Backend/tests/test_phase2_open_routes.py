"""Phase 2 (part 1): routes that used to be open now authenticate gradually and bind ids to the caller's tenant."""
import asyncio

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient

from utils import auth as A
from utils import auth_telemetry as T

WORKER = {"X-Worker-Internal-Token": "wk-secret", "X-User-ID": "u-w", "X-Company-ID": "c-1"}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("AI_GATEWAY_INTERNAL_TOKEN", "wk-secret")
    monkeypatch.delenv("AUTH_STRICT_IDENTITY", raising=False)
    monkeypatch.delenv("CRON_SECRET", raising=False)
    seen = []
    monkeypatch.setattr(T, "_incr_anon", lambda f: seen.append(f))
    return seen


def make_client():
    app = FastAPI()

    @app.get("/probe")
    async def probe(a: A.RequestAuth = Depends(A.get_request_auth_gradual)):
        return {"user": a.user_id, "source": a.source, "company": a.company_id}

    @app.post("/cron")
    async def cron(_: None = Depends(A.require_cron_caller)):
        return {"ok": True}

    return TestClient(app)


def run(coro):
    return asyncio.run(coro)


# ---------- gradual authentication ----------

def test_anonymous_is_allowed_and_counted_while_strict_is_off(env):
    r = make_client().get("/probe")
    assert r.status_code == 200 and r.json()["source"] == "anonymous-allowed" and r.json()["user"] is None
    import time; time.sleep(0.2)
    assert len(env) == 1 and "/probe" in env[0]


def test_anonymous_is_rejected_in_strict_mode(monkeypatch):
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert make_client().get("/probe").status_code == 401


def test_valid_worker_credential_gives_a_real_identity_in_both_modes(monkeypatch):
    c = make_client()
    r = c.get("/probe", headers=WORKER)
    assert r.json() == {"user": "u-w", "source": "internal-worker", "company": "c-1"}
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert c.get("/probe", headers=WORKER).json()["user"] == "u-w"


def test_wrong_worker_token_is_not_an_identity(monkeypatch):
    bad = dict(WORKER, **{"X-Worker-Internal-Token": "nope"})
    assert make_client().get("/probe", headers=bad).json()["user"] is None  # off: allowed anonymous, counted
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert make_client().get("/probe", headers=bad).status_code == 401


def test_bare_x_user_id_is_never_an_identity_on_gradual_routes(monkeypatch):
    c = make_client()
    r = c.get("/probe", headers={"X-User-ID": "victim", "X-Company-ID": "other"})
    assert r.json()["user"] is None  # the header alone grants nothing here
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert c.get("/probe", headers={"X-User-ID": "victim"}).status_code == 401


# ---------- tenant binding ----------

def _a(user="u1", company="c1", source="firebase"):
    return A.RequestAuth(user_id=user, email=None, source=source, claims=None, company_id=company)


def test_company_check_passes_anonymous_and_missing_ids():
    run(A.assert_company_access_if_known(A.RequestAuth(user_id=None, email=None, source="anonymous-allowed", claims=None), "c9"))
    run(A.assert_company_access_if_known(_a(), None))


def test_company_check_blocks_other_tenants_and_allows_developers(monkeypatch):
    import utils.db.permissions as P

    async def fake(user_id, company_id):
        return company_id == "c1" or user_id == "dev"

    monkeypatch.setattr(P, "check_company_access", fake)
    run(A.assert_company_access_if_known(_a(), "c1"))
    with pytest.raises(HTTPException) as e:
        run(A.assert_company_access_if_known(_a(), "c2"))
    assert e.value.status_code == 403
    run(A.assert_company_access_if_known(_a(user="dev"), "c2"))


def test_worker_identity_is_bound_to_its_own_company():
    run(A.assert_company_access_if_known(_a(source="internal-worker"), "c1"))
    with pytest.raises(HTTPException):
        run(A.assert_company_access_if_known(_a(source="internal-worker"), "c2"))


class _Client:
    def __init__(self, pm=None, tm=None, boom=False):
        self.pm, self.tm, self.boom, self.t = pm, tm, boom, None

    def table(self, name):
        if self.boom:
            raise RuntimeError("db")
        self.t = name
        return self

    def select(self, *a): return self
    def eq(self, *a): return self
    def limit(self, *a): return self

    def execute(self):
        class R: pass
        r = R(); r.data = self.pm if self.t == "processed_modules" else self.tm; return r


def _module_access(monkeypatch, client, who):
    import utils.auth_bridge as AB
    import utils.db.permissions as P

    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: client)

    async def fake(user_id, company_id):
        return company_id == "c1"

    monkeypatch.setattr(P, "check_company_access", fake)
    return run(A.assert_module_access_if_known(who, module_id="m1"))


def test_module_of_another_company_is_forbidden(monkeypatch):
    with pytest.raises(HTTPException) as e:
        _module_access(monkeypatch, _Client(tm=[{"company_id": "c2"}]), _a())
    assert e.value.status_code == 403


def test_module_of_own_company_passes_and_an_unknown_id_is_denied(monkeypatch):
    _module_access(monkeypatch, _Client(tm=[{"company_id": "c1"}]), _a())
    with pytest.raises(HTTPException) as e:
        _module_access(monkeypatch, _Client(tm=[]), _a())
    assert e.value.status_code == 404  # no silent pass for an id that matches nothing


def _any_id(monkeypatch, pm, tm):
    import utils.auth_bridge as AB
    import utils.db.permissions as P

    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: _Client(pm=pm, tm=tm))

    async def fake(user_id, company_id):
        return company_id == "c1"

    monkeypatch.setattr(P, "check_company_access", fake)
    return run(A.assert_module_access_if_known(_a(), any_id="x"))


def test_ambiguous_id_is_checked_as_whatever_it_is(monkeypatch):
    # tts / gpt-video accept `processed_module_id or module_id`: a SPRINT id used to match no processed row and pass
    _any_id(monkeypatch, pm=[], tm=[{"company_id": "c1"}])                       # a sprint of my company
    with pytest.raises(HTTPException) as e:
        _any_id(monkeypatch, pm=[], tm=[{"company_id": "c2"}])                   # a sprint of another company
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        _any_id(monkeypatch, pm=[{"original_module_id": "s"}], tm=[{"company_id": "c2"}])  # processed module, foreign
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        _any_id(monkeypatch, pm=[], tm=[])                                       # matches nothing: denied
    assert e.value.status_code == 404


def test_lookup_failure_for_an_identified_caller_denies_instead_of_passing(monkeypatch):
    with pytest.raises(HTTPException) as e:
        _module_access(monkeypatch, _Client(boom=True), _a())
    assert e.value.status_code == 503


def test_pairing_own_module_id_with_a_foreign_processed_module_id_is_forbidden(monkeypatch):
    import utils.auth_bridge as AB
    import utils.db.permissions as P

    class Two(_Client):
        def __init__(self):
            super().__init__(pm=[{"original_module_id": "foreign-sprint"}])
            self.mod = None
        def eq(self, col, val):
            if col == "module_id":
                self.mod = val
            return self
        def execute(self):
            class R: pass
            r = R()
            if self.t == "processed_modules":
                r.data = self.pm
            else:
                r.data = [{"company_id": "c1" if self.mod == "my-sprint" else "c2"}]
            return r

    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: Two())

    async def fake(user_id, company_id):
        return company_id == "c1"

    monkeypatch.setattr(P, "check_company_access", fake)
    with pytest.raises(HTTPException) as e:
        run(A.assert_module_access_if_known(_a(), module_id="my-sprint", processed_module_id="victim-pm"))
    assert e.value.status_code == 403


def test_processed_module_resolves_through_its_sprint(monkeypatch):
    import utils.auth_bridge as AB
    import utils.db.permissions as P

    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: _Client(pm=[{"original_module_id": "m1"}], tm=[{"company_id": "c2"}]))

    async def fake(user_id, company_id):
        return company_id == "c1"

    monkeypatch.setattr(P, "check_company_access", fake)
    with pytest.raises(HTTPException):
        run(A.assert_module_access_if_known(_a(), processed_module_id="pm1"))


# ---------- cron ----------

def test_cron_without_a_secret_is_allowed_and_counted_until_strict(monkeypatch, env):
    assert make_client().post("/cron").status_code == 200
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert make_client().post("/cron").status_code == 503  # strict + no CRON_SECRET configured: fail closed


def test_cron_wrong_secret_is_always_forbidden(monkeypatch):
    monkeypatch.setenv("CRON_SECRET", "s3cret")
    c = make_client()
    assert c.post("/cron", headers={"X-Cron-Secret": "wrong"}).status_code == 403
    assert c.post("/cron", headers={"X-Cron-Secret": "s3cret"}).status_code == 200
    assert c.post("/cron").status_code == 200  # missing + strict off: allowed and counted
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    assert c.post("/cron").status_code == 403
    assert c.post("/cron", headers={"X-Cron-Secret": "s3cret"}).status_code == 200


# ---------- specific fixes ----------

def test_employees_bootstrap_authorizes_before_serving_the_shared_cache(monkeypatch):
    import utils.db.employees_db as E

    monkeypatch.setattr(E, "get_cache", lambda k: {"users": ["another company's data"]})

    async def deny(*a):
        return False

    monkeypatch.setattr(E, "check_user_permission", deny)
    monkeypatch.setattr(E, "check_company_access", deny)
    out = run(E.get_employees_bootstrap("u1", "c-other"))
    assert out["data"] is None and "denied" in out["error"].lower()


def test_gpt_video_router_keeps_its_addon_dependency():
    import gpt_video_generation.route as g

    assert [r.path for r in g.router.routes] == ["/gpt-video"]
    assert len(g.router.dependencies) == 1


def test_route_modules_use_the_gradual_dependency():
    import inspect
    import routes.admin_uploads as au, tts.route as tts, start_content_generation.route as sc
    import content_generation_progress.route as cg, routes.ingest_processed_module as ip, ingestion.embedder as em

    for fn in (au.validate_reviewer, au.get_module_assignment_count, au.get_company_modules, tts.GET, tts.POST,
               sc.POST, cg.GET, ip.ingest_processed_module_endpoint, em.embed_query_api):
        deps = [p.default.dependency for p in inspect.signature(fn).parameters.values() if hasattr(p.default, "dependency")]
        assert A.get_request_auth_gradual in deps, fn.__name__
