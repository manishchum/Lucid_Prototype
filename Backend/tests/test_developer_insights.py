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
                avg_seconds_per_learner=secs / max(learners, 1), avg_progress_pct=60.0, avg_watched_pct=45.0,
                completed_learners=1, completion_pct=comp, avg_content_seconds=300.0, openers=10, reach_pct=20.0)


# ---- shaping ---------------------------------------------------------------

def test_shape_empty_inputs_gives_valid_zeroed_structure():
    out = shape_content_response([], [], [], [])
    assert out["modules"] == [] and out["peak_times"] == [] and out["outcomes"] == []
    assert out["languages"] == [] and out["unconsumed"] == [] and out["daily"] == []
    assert out["health"] == {"last_received_at": None, "per_day": [], "by_surface": [], "by_app_version": []}
    assert out["weekday_counts"] == {str(i): 0 for i in range(1, 8)}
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
    assert out["peak_times"] == [{"dow": 1, "hour": 13, "content_type": "video", "sessions": 4, "learners": 3,
                                  "watched_seconds": 0}]
    assert out["summary"]["all"]["learners"] == 4 and out["summary"]["podcast"]["sessions"] == 0
    assert out["summary"]["all"]["avg_watched_pct"] == 41.2 and out["summary"]["all"]["avg_progress_pct"] == 56.7


# ---- endpoints -------------------------------------------------------------

def _client(monkeypatch, is_developer=True, payload=None, fail=False,
            token_email="dev@workfloww.ai", db_email="dev@workfloww.ai", claims="verified", live_level=6):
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

    def fake_fetch(company, days, surface, language=None, exclude_internal=True, tz="Asia/Kolkata",
                   date_from=None, date_to=None):
        calls["fetch"].append((company, days, surface))
        calls.setdefault("full", []).append(dict(language=language, exclude_internal=exclude_internal, tz=tz,
                                                 date_from=date_from, date_to=date_to))
        if fail:
            raise RuntimeError("db down")
        return payload or {"summary": {}, "modules": [], "peak_times": [], "outcomes": [], "meta": {"days": days}}

    def fake_module(module, company, days, surface, language=None, exclude_internal=True, tz="Asia/Kolkata",
                    date_from=None, date_to=None):
        calls.setdefault("module", []).append((module, company, days, language, exclude_internal, tz))
        return {"processed_module_id": module, "module_title": "T", "by_format": [], "languages": [],
                "surfaces": [], "daily": [], "hours": [], "meta": {"days": days}}

    monkeypatch.setattr(di, "check_user_permission", fake_perm)
    monkeypatch.setattr(di, "_live_developer_level", lambda uid: live_level)
    monkeypatch.setattr(svc, "fetch_module_detail", fake_module)
    monkeypatch.setattr(svc, "list_languages", lambda: ["en", "hinglish"])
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
    assert body["languages"] == ["en", "hinglish"] and body["max_range_days"] == 365
    assert body["default_timezone"] == "Asia/Kolkata" and {"id": "UTC", "label": "UTC"} in body["timezones"]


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


# ---- v2: filters, timezone, range, module endpoint, expired role --------------------------------------

def test_new_filters_pass_through(monkeypatch):
    client, calls = _client(monkeypatch)
    r = client.get("/api/developer/insights/content", params={
        "language": "hinglish", "exclude_internal": "false", "tz": "UTC",
        "date_from": "2026-12-01", "date_to": "2026-12-10"})
    assert r.status_code == 200
    full = calls["full"][0]
    assert full["language"] == "hinglish" and full["exclude_internal"] is False and full["tz"] == "UTC"
    assert str(full["date_from"]) == "2026-12-01" and str(full["date_to"]) == "2026-12-10"


def test_internal_staff_are_excluded_by_default(monkeypatch):
    client, calls = _client(monkeypatch)
    client.get("/api/developer/insights/content")
    assert calls["full"][0]["exclude_internal"] is True and calls["full"][0]["tz"] == "Asia/Kolkata"


@pytest.mark.parametrize("params", [
    {"tz": "Mars/Base"}, {"tz": "../../etc"},
    {"date_from": "2026-12-01"},                                            # half a range
    {"date_from": "2026-12-10", "date_to": "2026-12-01"},                   # reversed
    {"date_from": "2025-01-01", "date_to": "2026-12-01"},                   # longer than 365 days
    {"date_from": "2999-01-01", "date_to": "2999-01-05"},                   # in the future
    {"date_from": "yesterday", "date_to": "today"},
    {"language": "x" * 40}, {"language": "a b"}, {"language": "x;drop"},
    {"exclude_internal": "maybe"},
])
def test_v2_bad_params_rejected(monkeypatch, params):
    client, calls = _client(monkeypatch)
    assert client.get("/api/developer/insights/content", params=params).status_code == 422
    assert calls["fetch"] == []


def test_days_is_ignored_when_a_custom_range_is_given(monkeypatch):
    client, calls = _client(monkeypatch)
    r = client.get("/api/developer/insights/content", params={"days": 5, "date_from": "2026-12-01", "date_to": "2026-12-05"})
    assert r.status_code == 200 and len(calls["fetch"]) == 1


def test_cache_key_separates_every_filter(monkeypatch):
    client, calls = _client(monkeypatch)
    for params in ({}, {"language": "en"}, {"exclude_internal": "false"}, {"tz": "UTC"}, {"surface": "web"}):
        client.get("/api/developer/insights/content", params=params)
        client.get("/api/developer/insights/content", params=params)
    assert len(calls["fetch"]) == 5


def test_module_endpoint(monkeypatch):
    client, calls = _client(monkeypatch)
    pm = str(uuid.uuid4())
    r = client.get(f"/api/developer/insights/modules/{pm}", params={"language": "en", "tz": "UTC"})
    assert r.status_code == 200 and r.json()["processed_module_id"] == pm
    assert calls["module"][0][0] == pm and calls["module"][0][3] == "en" and calls["module"][0][5] == "UTC"
    assert client.get("/api/developer/insights/modules/not-a-uuid").status_code == 422
    assert client.get(f"/api/developer/insights/modules/{pm}", params={"tz": "Mars/Base"}).status_code == 422


def test_module_endpoint_is_developer_only(monkeypatch):
    client, calls = _client(monkeypatch, is_developer=False)
    assert client.get(f"/api/developer/insights/modules/{uuid.uuid4()}").status_code == 403
    assert calls.get("module") is None


# ---- 403 reasons ---------------------------------------------------------------------------------------

def _code(resp):
    return resp.json()["detail"]["code"]


def test_403_reason_codes(monkeypatch):
    path = "/api/developer/insights/content"
    c, _ = _client(monkeypatch, is_developer=False)
    r = c.get(path)
    assert r.status_code == 403 and _code(r) == "not_developer" and r.json()["detail"]["message"]
    c, _ = _client(monkeypatch, claims={"email_verified": False})
    assert _code(c.get(path)) == "email_unverified"
    c, _ = _client(monkeypatch, claims=None)
    assert _code(c.get(path)) == "email_unverified"
    c, _ = _client(monkeypatch, token_email="dev@gmail.com", db_email="dev@gmail.com")
    assert _code(c.get(path)) == "not_internal_domain"
    c, _ = _client(monkeypatch, db_email="dev@customer.com")
    assert _code(c.get(path)) == "not_internal_domain"


def test_expired_or_inactive_developer_role_is_denied_even_if_permission_check_passes(monkeypatch):
    # check_user_permission ignores expires_at; the live-assignment check must still stop it
    client, calls = _client(monkeypatch, is_developer=True, live_level=3)
    r = client.get("/api/developer/insights/content")
    assert r.status_code == 403 and _code(r) == "not_developer" and calls["fetch"] == []


def test_live_role_lookup_failure_fails_closed(monkeypatch):
    import routes.developer_insights as di
    client, calls = _client(monkeypatch)

    def boom(uid):
        raise RuntimeError("db down")

    monkeypatch.setattr(di, "_live_developer_level", boom)
    assert client.get("/api/developer/insights/content").status_code == 403 and calls["fetch"] == []


# ---- service: window, paging, shaping ---------------------------------------------------------------

def test_window_presets_are_local_calendar_days_including_today():
    from datetime import datetime, timezone
    from services.developer_insights_service import resolve_window

    now = datetime(2026, 12, 29, 20, 0, tzinfo=timezone.utc)          # 29 Dec 20:00 UTC = 30 Dec 01:30 IST
    p_from, p_to, counts, custom, span = resolve_window(7, None, None, "Asia/Kolkata", now)
    assert custom is False and span == 7 and p_to == now
    # 7 local days ending Tue 30 Dec (IST) => starts Wed 24 Dec 00:00 IST = 23 Dec 18:30 UTC
    assert p_from == datetime(2026, 12, 23, 18, 30, tzinfo=timezone.utc)
    assert sum(counts.values()) == 7 and counts["2"] == 1            # Tuesday appears once
    p_from_utc, *_ = resolve_window(7, None, None, "UTC", now)
    assert p_from_utc == datetime(2026, 12, 23, 0, 0, tzinfo=timezone.utc)


def test_window_custom_range_is_inclusive_and_counts_weekdays():
    from datetime import date, datetime, timezone
    from services.developer_insights_service import resolve_window

    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    p_from, p_to, counts, custom, span = resolve_window(30, date(2026, 12, 1), date(2026, 12, 14), "UTC", now)
    assert custom is True and span == 14
    assert p_from == datetime(2026, 12, 1, tzinfo=timezone.utc) and p_to == datetime(2026, 12, 15, tzinfo=timezone.utc)
    assert all(v == 2 for v in counts.values())                        # two full weeks


def test_window_errors():
    from datetime import date, datetime, timezone
    from services.developer_insights_service import WindowError, resolve_window

    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    for bad in [(date(2026, 12, 1), None), (None, date(2026, 12, 1)),
                (date(2026, 12, 9), date(2026, 12, 1)), (date(2025, 1, 1), date(2026, 12, 1)),
                (date(2027, 1, 1), date(2027, 1, 2))]:
        with pytest.raises(WindowError):
            resolve_window(30, bad[0], bad[1], "UTC", now)


def test_rpc_all_pages_past_the_row_cap():
    from services.developer_insights_service import _rpc_all

    rows = [{"i": i} for i in range(2500)]

    class _Res:
        def __init__(self, data):
            self.data = data

    class _Builder:
        def __init__(self):
            self.rng = None

        def range(self, a, b):
            self.rng = (a, b)
            return self

        def execute(self):
            a, b = self.rng
            return _Res(rows[a:b + 1])

    class _DB:
        calls = 0

        def rpc(self, name, params):
            _DB.calls += 1
            return _Builder()

    out = _rpc_all(_DB(), "f", {}, page=1000)
    assert len(out) == 2500 and out[0]["i"] == 0 and out[-1]["i"] == 2499 and _DB.calls == 3
    assert _rpc_all(_DB(), "f", {}, page=5000) == rows                  # fits in one page


def test_num_handles_strings_and_decimals():
    from decimal import Decimal
    from services.developer_insights_service import _num

    assert _num("34.8") == 34.8 and _num("12") == 12 and _num(Decimal("3.5")) == 3.5
    assert _num(None) is None and _num("x") is None and _num(7) == 7


def test_shape_v2_modules_languages_unconsumed_daily_health():
    out = shape_content_response(
        [_cons(PM1, "Alpha", "podcast", 2, 2, 400)], [], [], [],
        languages=[dict(language="en", content_type="podcast", learners=2, sessions=2, total_seconds=400, avg_watched_pct="55.5"),
                   dict(language="en", content_type="quiz", learners=1)],
        unconsumed=[dict(processed_module_id=PM2, module_title="Beta", has_podcast=True, has_video=False, openers=4)],
        daily=[dict(day="2026-12-29", content_type="video", sessions=3, learners=2, total_seconds=90)],
        health={"last_received_at": "2026-12-29T10:00:00+00:00", "per_day": [{"day": "2026-12-29", "sessions": 3}]},
        weekday_counts={"1": 4, "2": 5, "3": 4, "4": 4, "5": 4, "6": 4, "7": 4})
    m = out["modules"][0]
    assert m["openers"] == 10 and m["podcast"]["reach_pct"] == 20.0 and m["podcast"]["avg_seconds_per_learner"] == 200.0
    assert m["podcast"]["completed_learners"] == 1
    assert out["languages"] == [{"language": "en", "content_type": "podcast", "learners": 2, "sessions": 2,
                                 "total_seconds": 400, "avg_watched_pct": 55.5}]       # unknown type dropped, string -> number
    assert out["unconsumed"][0] == {"processed_module_id": PM2, "module_title": "Beta", "has_podcast": True,
                                    "has_video": False, "openers": 4}
    assert out["daily"][0]["content_type"] == "video" and out["health"]["per_day"][0]["sessions"] == 3
    assert out["weekday_counts"]["2"] == 5


def test_shape_module_detail_always_has_all_keys():
    from services.developer_insights_service import shape_module_detail

    out = shape_module_detail(PM1, {})
    assert out["by_format"] == [] and out["languages"] == [] and out["surfaces"] == [] and out["daily"] == [] and out["hours"] == []
    out = shape_module_detail(PM1, {"module_title": "A", "by_format": [{"content_type": "podcast", "learners": 1, "sessions": "2",
                                                                         "total_seconds": 30, "avg_watched_pct": "50.0"}]})
    assert out["module_title"] == "A" and out["by_format"][0]["sessions"] == 2 and out["by_format"][0]["avg_watched_pct"] == 50.0


def test_internal_domains_come_from_the_gate_setting(monkeypatch):
    from services.developer_insights_service import internal_domains

    assert internal_domains() == ["workfloww.ai"]
    monkeypatch.setenv("INSIGHTS_ALLOWED_EMAIL_DOMAINS", "Workfloww.ai, @partner.io ,")
    assert internal_domains() == ["partner.io", "workfloww.ai"]
