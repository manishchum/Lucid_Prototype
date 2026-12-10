from starlette.datastructures import Headers

from utils import auth_telemetry as t


def H(**kw):
    return Headers({k.replace("_", "-"): v for k, v in kw.items()})


def test_no_identity_headers_is_not_counted():
    assert t.build_field(H(authorization="Bearer abc", x_platform="web"), "/api/x") is None


def test_user_header_only_with_bearer_and_version():
    f = t.build_field(H(x_user_id="u", authorization="Bearer a", x_platform="Mobile", x_client_version="1.4.5"), "/api/users/{id}")
    assert f == "mobile|1.4.5|/api/users/{id}|x-user-id|yes"


def test_both_headers_without_bearer_old_client():
    f = t.build_field(H(x_user_id="u", x_company_id="c"), None)
    assert f == "unknown|none|unmatched|both|no"


def test_hostile_header_values_are_sanitised_and_bounded():
    f = t.build_field(H(x_company_id="c", x_platform="we\nb;;|x", x_client_version="1.0|evil" * 10), "/p")
    parts = f.split("|")
    assert len(parts) == 5  # separator injection impossible
    assert len(parts[1]) <= 16


def test_middleware_records_only_after_routing_and_never_breaks_requests(monkeypatch):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    seen = []
    monkeypatch.setattr(t, "_incr", lambda field: seen.append(field))

    app = FastAPI()

    @app.middleware("http")
    async def mw(request: Request, call_next):
        resp = await call_next(request)
        t.record_legacy_header_use(request)
        return resp

    @app.get("/items/{item_id}")
    async def item(item_id: str):
        return {"ok": item_id}

    c = TestClient(app)
    assert c.get("/items/7", headers={"X-User-ID": "u", "X-Platform": "web"}).status_code == 200
    assert c.get("/items/8").status_code == 200
    assert seen == ["web|none|/items/{item_id}|x-user-id|no"]


def test_redis_failure_is_swallowed(monkeypatch):
    import utils.redis_client as rc

    class Boom:
        def pipeline(self):
            raise RuntimeError("redis down")

    monkeypatch.setattr(rc, "redis_client", Boom())
    t._incr("web|none|/x|both|no")  # must not raise
