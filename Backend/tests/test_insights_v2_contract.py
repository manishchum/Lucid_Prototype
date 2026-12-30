"""
The service must call every insights_v2_* function with exactly the parameter names the SQL migration
declares (a mismatch would only show up in production otherwise), and return the documented shape.
"""
import os
import re
import sys
import uuid
from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import services.developer_insights_service as svc

MIGRATION = os.path.join(os.path.dirname(__file__), "..", "migrations", "20261229_01_insights_v2.sql")


def _declared_signatures():
    """function name -> ordered list of parameter names, parsed from the migration."""
    sql = open(MIGRATION, encoding="utf-8").read()
    out = {}
    for m in re.finditer(r"CREATE OR REPLACE FUNCTION public\.(insights_v2_\w+)\((.*?)\)\s*RETURNS", sql, re.S):
        params = [p.strip().split()[0] for p in m.group(2).split(",") if p.strip()]
        out[m.group(1)] = params
    return out


class _Res:
    def __init__(self, data):
        self.data = data


class _Builder:
    def __init__(self, db, name, params):
        self.db, self.name, self.params, self.rng = db, name, params, None

    def range(self, a, b):
        self.rng = (a, b)
        return self

    def execute(self):
        self.db.calls.append((self.name, self.params))
        if self.name == "insights_v2_health":
            return _Res({"last_received_at": "2026-12-29T10:00:00+00:00", "per_day": [], "by_surface": [], "by_app_version": []})
        if self.name == "insights_v2_module_detail":
            return _Res({"module_title": "M", "by_format": [], "languages": [], "surfaces": [], "daily": [], "hours": []})
        if self.name == "insights_v2_tracking_started":
            return _Res("2026-12-28T07:34:12+00:00")
        if self.name == "insights_v2_language_options":
            return _Res(["en", "hinglish"])
        return _Res([])


class _DB:
    def __init__(self):
        self.calls = []

    def rpc(self, name, params):
        return _Builder(self, name, params)


def test_every_function_the_service_calls_exists_with_matching_parameter_names(monkeypatch):
    declared = _declared_signatures()
    assert {"insights_v2_consumption", "insights_v2_summary", "insights_v2_peak_times", "insights_v2_outcomes",
            "insights_v2_languages", "insights_v2_unconsumed", "insights_v2_daily", "insights_v2_health",
            "insights_v2_module_detail", "insights_v2_language_options", "insights_v2_tracking_started"} <= set(declared)

    db = _DB()
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)
    monkeypatch.delenv("INSIGHTS_TRACKING_STARTED_AT", raising=False)
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    cid, pm = str(uuid.uuid4()), str(uuid.uuid4())

    svc.fetch_content_insights(cid, 30, "web", "hinglish", True, "UTC", None, None, now=now)
    svc.fetch_module_detail(pm, cid, 30, None, None, True, "Asia/Kolkata", None, None, now=now)
    svc.list_languages()

    called = {}
    for name, params in db.calls:
        called.setdefault(name, []).append(sorted(params))
    internal_helpers = {"insights_v2_events", "insights_v2_internal_email"}      # only called by other SQL functions
    assert set(called) == set(declared) - internal_helpers, f"called {sorted(called)} vs declared {sorted(declared)}"
    for name, param_lists in called.items():
        for got in param_lists:
            assert got == sorted(declared[name]), f"{name}: service sends {got}, SQL declares {sorted(declared[name])}"


def test_values_sent_to_the_database(monkeypatch):
    db = _DB()
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)
    monkeypatch.delenv("INSIGHTS_TRACKING_STARTED_AT", raising=False)
    monkeypatch.setenv("INSIGHTS_ALLOWED_EMAIL_DOMAINS", "workfloww.ai")
    now = datetime(2026, 12, 29, 10, 0, tzinfo=timezone.utc)
    cid = str(uuid.uuid4())

    out = svc.fetch_content_insights(cid, 7, "mobile", "en", True, "Asia/Kolkata", None, None, now=now)
    by_name = {n: p for n, p in db.calls}
    cons = by_name["insights_v2_consumption"]
    assert cons["p_company"] == cid and cons["p_surface"] == "mobile" and cons["p_language"] == "en"
    assert cons["p_exclude_internal"] is True and cons["p_internal_domains"] == ["workfloww.ai"]
    assert cons["p_from"] == "2026-12-22T18:30:00+00:00"          # 29 Dec 15:30 IST: 7 local days = from 23 Dec 00:00 IST
    assert by_name["insights_v2_peak_times"]["p_tz"] == "Asia/Kolkata"
    assert by_name["insights_v2_outcomes"]["p_tracking_from"] == "2026-12-28T07:34:12+00:00"
    assert by_name["insights_v2_health"]["p_now"] == now.isoformat()

    meta = out["meta"]
    assert meta["timezone"] == "Asia/Kolkata" and meta["exclude_internal"] is True and meta["language"] == "en"
    assert meta["custom_range"] is False and meta["days"] == 7 and meta["tracking_started_at"] == "2026-12-28T07:34:12+00:00"
    # every key the page contract promises is present even for an empty database
    assert {"summary", "modules", "peak_times", "weekday_counts", "outcomes", "languages", "unconsumed",
            "daily", "health", "meta"} <= set(out)


def test_tracking_start_can_be_overridden_by_env(monkeypatch):
    db = _DB()
    monkeypatch.setattr("utils.auth_bridge.get_service_supabase_client", lambda: db)
    monkeypatch.setenv("INSIGHTS_TRACKING_STARTED_AT", "2027-01-15T00:00:00Z")
    now = datetime(2027, 2, 1, 10, 0, tzinfo=timezone.utc)
    out = svc.fetch_content_insights(None, 30, None, now=now)
    assert out["meta"]["tracking_started_at"] == "2027-01-15T00:00:00+00:00"
    assert all(n != "insights_v2_tracking_started" for n, _ in db.calls)
    monkeypatch.setenv("INSIGHTS_TRACKING_STARTED_AT", "not-a-date")      # ignored, falls back to the database
    out = svc.fetch_content_insights(None, 30, None, now=now)
    assert out["meta"]["tracking_started_at"] == "2026-12-28T07:34:12+00:00"
