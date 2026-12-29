"""Tests for the developer-only content insights endpoints and response shaping."""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.developer_insights_service import shape_content_response

PM1, PM2 = str(uuid.uuid4()), str(uuid.uuid4())


def _cons(pm, title, ct, learners, sessions, secs, comp=50.0):
    return dict(processed_module_id=pm, module_title=title, content_type=ct, learners=learners,
                sessions=sessions, total_seconds=secs, avg_seconds=secs / max(sessions, 1),
                avg_progress_pct=60.0, avg_watched_pct=45.0, completed_sessions=1, completion_pct=comp, avg_content_seconds=300.0)


# ---- shaping ---------------------------------------------------------------

def test_shape_empty_inputs_gives_valid_zeroed_structure():
    out = shape_content_response([], [], [], [])
    assert out["modules"] == [] and out["peak_times"] == [] and out["outcomes"] == []
    for k in ("podcast", "video", "all"):
        assert out["summary"][k] == {"sessions": 0, "learners": 0, "total_seconds": 0, "avg_seconds": None,
                                     "avg_progress_pct": None, "avg_watched_pct": None, "completion_pct": None}


def test_shape_modules_side_by_side_sorted_by_sessions():
    out = shape_content_response([
        _cons(PM1, "Alpha", "podcast", 2, 2, 400),
        _cons(PM1, "Alpha", "video", 1, 1, 100),
        _cons(PM2, "Beta", "video", 5, 9, 900),
    ], [], [], [])
    assert [m["module_title"] for m in out["modules"]] == ["Beta", "Alpha"]
    alpha = out["modules"][1]
    assert alpha["podcast"]["sessions"] == 2 and alpha["video"]["sessions"] == 1
    assert alpha["total_sessions"] == 3 and alpha["total_seconds"] == 500
    assert out["modules"][0]["podcast"] is None          # module with only video


def test_shape_outcomes_always_has_all_four_groups():
    out = shape_content_response([], [], [
        dict(processed_module_id=PM1, module_title="Alpha", format_group="both", learners=3, quizzed=2,
             passed=1, pass_rate=50.0, avg_score_pct=72.5),
    ], [])
    g = out["outcomes"][0]["groups"]
    assert set(g) == {"podcast_only", "video_only", "both", "neither"}
    assert g["both"]["pass_rate"] == 50.0 and g["both"]["avg_score_pct"] == 72.5
    assert g["neither"] == {"learners": 0, "quizzed": 0, "passed": 0, "pass_rate": None, "avg_score_pct": None}


def test_shape_ignores_unknown_content_type_and_group():
    out = shape_content_response(
        [_cons(PM1, "Alpha", "quiz", 1, 1, 10)], [], [dict(processed_module_id=PM1, format_group="weird", learners=1)], [])
    assert out["modules"][0]["podcast"] is None and out["modules"][0]["video"] is None
    assert out["outcomes"][0]["groups"]["both"]["learners"] == 0


def test_shape_peak_and_summary_passthrough():
    out = shape_content_response([], [dict(dow=1, hour=13, content_type="video", sessions=4, learners=3)], [], [
        dict(content_type="all", sessions=6, learners=4, total_seconds=943, avg_seconds=157.2,
             avg_progress_pct=56.7, avg_watched_pct=41.2, completion_pct=33.3)])
    assert out["peak_times"] == [{"dow": 1, "hour": 13, "content_type": "video", "sessions": 4, "learners": 3}]
    assert out["summary"]["all"]["learners"] == 4 and out["summary"]["podcast"]["sessions"] == 0
    assert out["summary"]["all"]["avg_watched_pct"] == 41.2 and out["summary"]["all"]["avg_progress_pct"] == 56.7


# ---- endpoints -------------------------------------------------------------

def _client(monkeypatch, is_developer=True, payload=None, fail=False,
            token_email="dev@workfloww.ai", db_email="dev@workfloww.ai", claims="verified"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import routes.developer_insights as di
    import services.developer_insights_service as svc
    from utils.auth import RequestAuth, get_request_auth_required

    calls = {"fetch": [], "perm": []}
    cache = {}

    async def fake_perm(user_id, role):
        calls["perm"].append((user_id, role))
        return is_developer

    def fake_fetch(company, days, surface):
        calls["fetch"].append((company, days, surface))
        if fail:
            raise RuntimeError("db down")
        return payload or {"summary": {}, "modules": [], "peak_times": [], "outcomes": [], "meta": {"days": days}}

    monkeypatch.setattr(di, "check_user_permission", fake_perm)
    monkeypatch.setattr(di, "_lookup_db_email", lambda uid: db_email)
    monkeypatch.setattr(di, "get_cache", lambda k: cache.get(k))
    monkeypatch.setattr(di, "set_cache", lambda k, v, ttl=0: cache.__setitem__(k, v))
    monkeypatch.setattr(svc, "fetch_content_insights", fake_fetch)
    monkeypatch.setattr(svc, "list_companies", lambda: [{"company_id": "c1", "name": "Acme"}])

    if claims == "verified":
        claims = {"email_verified": True}
    app = FastAPI()
    app.include_router(di.router)
    app.dependency_overrides[get_request_auth_required] = lambda: RequestAuth(
        user_id="dev-1", email=token_email, source="test", claims=claims)
    return TestClient(app), calls


@pytest.mark.parametrize("path", ["/api/developer/insights/filters", "/api/developer/insights/content"])
def test_non_developer_gets_403_and_nothing_is_fetched(monkeypatch, path):
    client, calls = _client(monkeypatch, is_developer=False)
    r = client.get(path)
    assert r.status_code == 403
    assert calls["fetch"] == [] and calls["perm"] == [("dev-1", "developer")]


def test_developer_gets_content_and_params_pass_through(monkeypatch):
    client, calls = _client(monkeypatch)
    cid = str(uuid.uuid4())
    r = client.get("/api/developer/insights/content", params={"company_id": cid, "days": 7, "surface": "mobile"})
    assert r.status_code == 200 and r.json()["meta"]["days"] == 7
    assert calls["fetch"] == [(cid, 7, "mobile")]


def test_defaults_are_all_companies_30_days_all_surfaces(monkeypatch):
    client, calls = _client(monkeypatch)
    assert client.get("/api/developer/insights/content").status_code == 200
    assert calls["fetch"] == [(None, 30, None)]


@pytest.mark.parametrize("params", [{"days": 5}, {"days": 0}, {"company_id": "nope"}, {"surface": "tv"}])
def test_bad_params_rejected_with_422(monkeypatch, params):
    client, calls = _client(monkeypatch)
    assert client.get("/api/developer/insights/content", params=params).status_code == 422
    assert calls["fetch"] == []


def test_result_is_cached_per_filter_set(monkeypatch):
    client, calls = _client(monkeypatch)
    client.get("/api/developer/insights/content", params={"days": 30})
    client.get("/api/developer/insights/content", params={"days": 30})
    client.get("/api/developer/insights/content", params={"days": 90})
    assert len(calls["fetch"]) == 2          # 30d twice -> one fetch; 90d is a new key


def test_backend_failure_returns_generic_500(monkeypatch):
    client, _ = _client(monkeypatch, fail=True)
    r = client.get("/api/developer/insights/content")
    assert r.status_code == 500 and "db down" not in r.text


def test_filters_lists_companies(monkeypatch):
    client, _ = _client(monkeypatch)
    r = client.get("/api/developer/insights/filters")
    assert r.status_code == 200
    body = r.json()
    assert body["companies"] == [{"company_id": "c1", "name": "Acme"}]
    assert body["days"] == [7, 30, 90] and body["surfaces"] == ["web", "mobile"]


# ---- internal-staff allowlist (on top of the DEVELOPER role) ----------------

@pytest.mark.parametrize("kw", [
    dict(token_email="dev@gmail.com", db_email="dev@gmail.com"),                       # not internal
    dict(token_email="dev@workfloww.ai", db_email="dev@customer.com"),                 # db email differs
    dict(token_email="dev@customer.com", db_email="dev@workfloww.ai"),                 # token email differs
    dict(token_email="dev@xworkfloww.ai", db_email="dev@xworkfloww.ai"),               # look-alike
    dict(token_email="dev@workfloww.ai.evil.com", db_email="dev@workfloww.ai.evil.com"),
    dict(token_email="dev@sub.workfloww.ai", db_email="dev@sub.workfloww.ai"),         # no subdomains
    dict(token_email=None, db_email="dev@workfloww.ai"),                               # no verified email
    dict(token_email="dev@workfloww.ai", db_email=None),                               # no stored email
    dict(claims={"email_verified": False}),                                            # unverified email
    dict(claims=None),                                                                 # no verified token claims
    dict(claims={}),                                                                   # claim missing
    dict(claims={"email_verified": "true"}),                                           # must be exactly True
])
def test_developer_role_without_internal_email_is_denied(monkeypatch, kw):
    client, calls = _client(monkeypatch, **kw)
    for path in ("/api/developer/insights/filters", "/api/developer/insights/content"):
        assert client.get(path).status_code == 403
    assert calls["fetch"] == []


def test_internal_email_is_case_insensitive_and_verified_claim_ok(monkeypatch):
    client, _ = _client(monkeypatch, token_email="Dev@WorkFloww.AI", db_email="dev@workfloww.ai",
                        claims={"email_verified": True})
    assert client.get("/api/developer/insights/content").status_code == 200


def test_allowed_domains_configurable_via_env(monkeypatch):
    monkeypatch.setenv("INSIGHTS_ALLOWED_EMAIL_DOMAINS", "workfloww.ai, partner.io")
    client, _ = _client(monkeypatch, token_email="a@partner.io", db_email="a@partner.io")
    assert client.get("/api/developer/insights/content").status_code == 200


def test_db_lookup_failure_fails_closed(monkeypatch):
    import routes.developer_insights as di
    client, _ = _client(monkeypatch)

    def boom(uid):
        raise RuntimeError("db down")

    monkeypatch.setattr(di, "_lookup_db_email", boom)
    assert client.get("/api/developer/insights/content").status_code == 403
