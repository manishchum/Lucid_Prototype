"""Phase 2 (part 2): identities and companies named in bodies/headers are never trusted over the verified caller."""
import asyncio
import json

import pytest
from fastapi import HTTPException

from utils import auth as A


def run(c):
    return asyncio.run(c)


def ctx(user="u1", company="c1", source="firebase"):
    return A.RequestAuth(user_id=user, email=None, source=source, claims=None, company_id=company)


@pytest.fixture
def access(monkeypatch):
    import utils.db.permissions as P

    async def fake(user_id, company_id):
        return company_id == "c1" or user_id == "dev"

    monkeypatch.setattr(P, "check_company_access", fake)


# ---------- resolve_acting_identity ----------

def test_identified_caller_always_acts_as_themselves(access):
    assert run(A.resolve_acting_identity(ctx(), "victim", None)) == ("u1", "c1")
    assert run(A.resolve_acting_identity(ctx(), "victim", "c1")) == ("u1", "c1")


def test_body_company_of_another_tenant_is_forbidden(access):
    with pytest.raises(HTTPException) as e:
        run(A.resolve_acting_identity(ctx(), "u1", "c2"))
    assert e.value.status_code == 403


def test_developer_may_act_for_another_company(access):
    assert run(A.resolve_acting_identity(ctx(user="dev", company="c9"), "dev", "c2")) == ("dev", "c2")


def test_anonymous_legacy_values_only_when_unauthenticated():
    anon = A.RequestAuth(user_id=None, email=None, source="anonymous-allowed", claims=None)
    assert run(A.resolve_acting_identity(anon, "b-user", "b-comp")) == ("b-user", "b-comp")


# ---------- task_manager / text_analysis ----------

def test_header_company_is_ignored_unless_allowed(access):
    import task_manager.route as tm

    assert run(tm.resolve_company_id_verified(ctx(), None)) == "c1"
    other = "11111111-1111-1111-1111-111111111111"
    with pytest.raises(HTTPException) as e:
        run(tm.resolve_company_id_verified(ctx(), other))
    assert e.value.status_code == 403
    assert run(tm.resolve_company_id_verified(ctx(user="dev"), other)) == other
    assert run(tm.resolve_company_id_verified(ctx(), "not-a-uuid")) == "c1"  # junk header is ignored


def test_old_sync_resolver_no_longer_returns_the_caller_supplied_company(monkeypatch):
    import task_manager.route as tm

    class Q:
        def table(self, *_): return self
        def select(self, *_): return self
        def eq(self, *_): return self
        def single(self): return self
        def execute(self):
            class R: data = {"company_id": "home"}
            return R()

    monkeypatch.setattr(tm, "get_service_supabase_client", lambda: Q())
    assert tm.resolve_company_id("u1", "11111111-1111-1111-1111-111111111111") == "home"


# ---------- voice_document ----------

def test_manager_status_ignores_the_x_user_id_header(monkeypatch):
    import voice_document.transcripts as vt

    asked = []

    async def fake(uid):
        asked.append(uid)
        return {"data": True, "error": None}

    monkeypatch.setattr(vt, "is_user_a_manager", fake)
    out = run(vt.check_manager_status(auth_ctx=ctx(), x_user_id="victim"))
    assert asked == ["u1"] and out == {"is_manager": True}


# ---------- module_chat POST (checks run before any AI/db work) ----------

class FakeRequest:
    def __init__(self, body): self._b = body
    async def json(self): return self._b


def test_module_chat_rejects_a_foreign_company_in_the_body(access):
    import module_chat.route as mc

    resp = run(mc.POST(FakeRequest({"user_message": "hi", "processed_module_id": "p", "company_id": "c2", "user_id": "victim"}), auth_ctx=ctx()))
    assert resp.status_code == 403


def test_module_chat_requires_an_identity(access):
    import module_chat.route as mc

    anon = A.RequestAuth(user_id=None, email=None, source="anonymous-allowed", claims=None)
    resp = run(mc.POST(FakeRequest({"user_message": "hi", "user_id": "victim", "company_id": "c1"}), auth_ctx=anon))
    assert resp.status_code == 401  # the body user_id is never a substitute for authentication


# ---------- studio generators ----------

@pytest.mark.parametrize("modname,fn,body", [
    ("flashcard_generation.route", "POST", {"content": "x", "company_id": "c2", "user_id": "victim"}),
    ("generate_mindmap.route", "POST", {"content": "x", "title": "t", "company_id": "c2", "user_id": "victim"}),
    ("generate_infographic.route", "POST", {"content": "x", "title": "t", "company_id": "c2", "user_id": "victim"}),
])
def test_generators_reject_billing_another_tenant(access, modname, fn, body):
    import importlib

    mod = importlib.import_module(modname)
    with pytest.raises(HTTPException) as e:
        run(getattr(mod, fn)(FakeRequest(body), auth_ctx=ctx()))
    assert e.value.status_code == 403


def test_gpt_feedback_no_longer_forwards_x_user_id():
    import inspect
    import gpt_feedback.route as gf

    src = inspect.getsource(gf.POST)
    assert 'auth_headers["X-User-ID"]' not in src
