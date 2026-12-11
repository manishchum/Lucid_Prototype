"""Phase 2 (part 5): forwarding the verified token to the database instead of identity headers."""
import time

import pytest

from utils import supabase_client as S


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", "https://example.supabase.co")
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "anon-key")
    monkeypatch.delenv("AUTH_DB_TOKEN_FORWARD", raising=False)
    S._user_client_cache.clear()
    S.clear_current_user_context()
    yield
    S.clear_current_user_context()
    S._user_client_cache.clear()


def _headers(client):
    return {k.lower(): v for k, v in client.postgrest.session.headers.items()}


def test_legacy_client_sends_identity_headers_and_no_user_token():
    h = _headers(S.get_user_supabase_client("u1", "c1"))
    assert h["x-user-id"] == "u1" and h["x-company-id"] == "c1"
    assert h["authorization"] == "Bearer anon-key"


def test_forwarded_token_replaces_the_identity_headers():
    h = _headers(S.get_user_supabase_client("u1", "c1", db_token="fb.jwt.token"))
    assert h["authorization"] == "Bearer fb.jwt.token"
    assert "x-user-id" not in h and "x-company-id" not in h
    assert h["apikey"] == "anon-key"  # PostgREST still needs the project key


def test_clients_are_cached_per_token_and_never_shared_across_tokens():
    a = S.get_user_supabase_client("u1", "c1", db_token="t1")
    assert S.get_user_supabase_client("u1", "c1", db_token="t1") is a
    assert S.get_user_supabase_client("u1", "c1", db_token="t2") is not a       # a refreshed token gets its own client
    assert S.get_user_supabase_client("u1", "c1") is not a                      # legacy client is separate


def test_context_keeps_the_token_only_while_user_and_company_are_unchanged():
    S.set_current_user_context("u1", "c1", db_token="tok", db_token_exp=time.time() + 600)
    S.set_current_user_context("u1", "c1", email="e@x.io")           # a later refresh of the same identity keeps it
    assert S.get_current_user_context().db_token == "tok"
    S.set_current_user_context("u1", "c-other")                      # developer act-as / override: company changed
    assert S.get_current_user_context().db_token is None
    S.set_current_user_context("u1", "c1", db_token="tok", db_token_exp=time.time() + 600)
    S.set_current_user_context("u2", "c1")                           # different user: never inherit
    assert S.get_current_user_context().db_token is None


def test_proxy_uses_the_token_and_falls_back_when_it_is_about_to_expire():
    proxy = S.ContextAwareSupabaseProxy()
    S.set_current_user_context("u1", "c1", db_token="tok", db_token_exp=time.time() + 600)
    assert _headers(proxy._resolve_client("t"))["authorization"] == "Bearer tok"
    S.set_current_user_context("u1", "c1", db_token="tok2", db_token_exp=time.time() + 5)   # <30s left
    h = _headers(proxy._resolve_client("t"))
    assert "x-user-id" in h and h["authorization"] == "Bearer anon-key"


def test_forwarding_is_off_by_default(monkeypatch):
    assert S.db_token_forward_enabled() is False
    monkeypatch.setenv("AUTH_DB_TOKEN_FORWARD", "true")
    assert S.db_token_forward_enabled() is True


def test_middleware_forwards_only_when_enabled_and_the_token_carries_matching_claims(monkeypatch):
    from fastapi.testclient import TestClient
    import main
    import utils.auth as A

    claims_ok = {"firebase": {"sign_in_provider": "password"}, "uid": "fb1", "exp": time.time() + 3000, "role": "authenticated",
                 "app_user_id": "u1", "app_company_id": "c1"}
    state = {"claims": claims_ok}
    monkeypatch.setattr(A, "_verify_token", lambda t: state["claims"])
    monkeypatch.setattr(A, "_resolve_internal_user_context", lambda e, f, c=None: ("u1", "c1"))

    if not any(getattr(r, "path", "") == "/_db_token_probe" for r in main.app.routes):
        @main.app.get("/_db_token_probe")
        async def probe():
            c = S.get_current_user_context()
            return {"token": c.db_token if c else "no-ctx", "company": c.company_id if c else None}

    client = TestClient(main.app)
    h = {"Authorization": "Bearer abc.def.ghi"}
    assert client.get("/_db_token_probe", headers=h).json()["token"] is None            # flag off: legacy headers
    monkeypatch.setenv("AUTH_DB_TOKEN_FORWARD", "true")
    assert client.get("/_db_token_probe", headers=h).json()["token"] == "abc.def.ghi"   # flag on + matching claims
    state["claims"] = {**claims_ok, "app_company_id": "other"}
    assert client.get("/_db_token_probe", headers=h).json()["token"] is None            # claims disagree: legacy
    state["claims"] = {k: v for k, v in claims_ok.items() if k not in ("role", "app_user_id", "app_company_id")}
    assert client.get("/_db_token_probe", headers=h).json()["token"] is None            # token without claims: legacy


def test_direct_callers_get_the_request_token_only_for_the_same_identity():
    S.set_current_user_context("u1", "c1", db_token="tok", db_token_exp=time.time() + 600)
    assert _headers(S.get_user_supabase_client("u1", "c1"))["authorization"] == "Bearer tok"
    other = _headers(S.get_user_supabase_client("u2", "c1"))                     # someone else's data path: no token
    assert "x-user-id" in other and other["authorization"] == "Bearer anon-key"
    other = _headers(S.get_user_supabase_client("u1", "c-other"))                # different company: no token
    assert "x-user-id" in other
