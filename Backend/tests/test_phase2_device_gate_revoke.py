"""Phase 2 (part 4): mandatory device binding (strict), mobile update gate, session revocation."""
import types

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from utils import auth as A
from utils import client_gate as G


# ---------- mobile update gate ----------

def H(**kw):
    return {k.replace("_", "-"): v for k, v in kw.items()}


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in ("MIN_MOBILE_VERSION", "MOBILE_STORE_URL", "AUTH_STRICT_IDENTITY", "AUTH_REVOKE_TOKENS_ON_DEACTIVATE"):
        monkeypatch.delenv(k, raising=False)


def test_gate_is_off_unless_configured():
    assert G.mobile_upgrade_required(H(x_platform="mobile"), "/api/x") is None


def test_old_mobile_builds_are_told_to_update(monkeypatch):
    monkeypatch.setenv("MIN_MOBILE_VERSION", "1.5.0")
    out = G.mobile_upgrade_required(H(x_platform="mobile"), "/api/x")  # old builds send no X-Client-Version
    assert out["code"] == "UPGRADE_REQUIRED" and out["min_version"] == "1.5.0"
    assert "play.google.com" in out["store_url"] and "com.workfloww.lucidmobile" in out["store_url"]
    assert G.mobile_upgrade_required(H(x_platform="mobile", x_client_version="1.4.5"), "/api/x")


@pytest.mark.parametrize("v", ["1.5.0", "1.5", "1.10.0", "2.0.0", "v1.5.0", "1.5.0-beta", "1.5.0.1"])
def test_supported_versions_pass(monkeypatch, v):
    monkeypatch.setenv("MIN_MOBILE_VERSION", "1.5.0")
    assert G.mobile_upgrade_required(H(x_platform="mobile", x_client_version=v), "/api/x") is None


def test_web_workers_health_and_bad_config_are_never_gated(monkeypatch):
    monkeypatch.setenv("MIN_MOBILE_VERSION", "1.5.0")
    assert G.mobile_upgrade_required(H(x_platform="web"), "/api/x") is None
    assert G.mobile_upgrade_required({}, "/api/x") is None
    assert G.mobile_upgrade_required(H(x_platform="mobile"), "/health") is None
    monkeypatch.setenv("MIN_MOBILE_VERSION", "not-a-version")
    assert G.mobile_upgrade_required(H(x_platform="mobile"), "/api/x") is None  # never lock every phone out


def test_store_link_can_be_overridden(monkeypatch):
    monkeypatch.setenv("MIN_MOBILE_VERSION", "1.5.0")
    monkeypatch.setenv("MOBILE_STORE_URL", "https://example.test/app")
    assert G.mobile_upgrade_required(H(x_platform="mobile"), "/api/x")["store_url"] == "https://example.test/app"


def test_middleware_answers_426_for_old_mobile_and_leaves_others_alone(monkeypatch):
    import main

    monkeypatch.setenv("MIN_MOBILE_VERSION", "1.5.0")
    c = TestClient(main.app)
    r = c.get("/health", headers={"X-Platform": "mobile"})
    assert r.status_code == 200
    r = c.get("/api/anything-old-clients-call", headers={"X-Platform": "mobile"})
    assert r.status_code == 426 and r.json()["code"] == "UPGRADE_REQUIRED"
    assert c.get("/api/anything-old-clients-call", headers={"X-Platform": "web"}).status_code != 426


# ---------- device binding ----------

class Req:
    def __init__(self, path): self.url = types.SimpleNamespace(path=path)


@pytest.fixture
def validated(monkeypatch):
    calls = []
    monkeypatch.setattr(A, "validate_device_session", lambda *a, **k: calls.append((a, k)))
    return calls


def test_legacy_mode_validates_only_when_a_device_id_is_sent(validated):
    A._check_device(Req("/api/x"), "u1", None, None, "web")
    assert validated == []                                   # stolen token without the header: never bound (legacy)
    A._check_device(Req("/api/x"), "u1", "dev-1", None, "web")
    assert len(validated) == 1
    A._check_device(Req("/api/x"), "u1", "dev-1", "true", "web")
    assert len(validated) == 1                               # register-session skip honoured anywhere (legacy)


def test_strict_mode_requires_a_device_id(monkeypatch, validated):
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    with pytest.raises(HTTPException) as e:
        A._check_device(Req("/api/x"), "u1", None, None, "web")
    assert e.value.status_code == 401 and e.value.detail == "Device_Required"
    A._check_device(Req("/api/x"), "u1", "dev-1", None, "mobile")
    assert validated[-1][0][:2] == ("u1", "dev-1")


def test_strict_register_skip_only_on_the_registration_routes(monkeypatch, validated):
    monkeypatch.setenv("AUTH_STRICT_IDENTITY", "true")
    A._check_device(Req("/api/auth/me"), "u1", None, "true", "web")
    A._check_device(Req("/api/auth/session"), "u1", "d", "true", "web")
    assert validated == []
    with pytest.raises(HTTPException):
        A._check_device(Req("/api/employees/bootstrap/c1"), "u1", None, "true", "web")  # cannot use the flag elsewhere
    A._check_device(Req("/api/employees/bootstrap/c1"), "u1", "d", "true", "web")      # with a device it is validated
    assert len(validated) == 1


# ---------- revocation ----------

def test_revoke_is_opt_in(monkeypatch):
    from utils.firebase_claims import revoke_enabled

    assert revoke_enabled() is False
    monkeypatch.setenv("AUTH_REVOKE_TOKENS_ON_DEACTIVATE", "true")
    assert revoke_enabled() is True


def test_revoke_clears_device_sessions_and_firebase_refresh_tokens(monkeypatch):
    import firebase_admin.auth as fa
    import utils.auth_bridge as AB
    import utils.auth as UA
    import utils.redis_client as RC
    from utils import firebase_claims as fc

    deleted, revoked = [], []

    class R:
        def delete(self, k): deleted.append(k); return 1

    monkeypatch.setattr(RC, "redis_client", R())
    monkeypatch.setattr(fa, "revoke_refresh_tokens", lambda uid: revoked.append(uid))
    monkeypatch.setattr(UA, "_ensure_firebase_admin_initialized", lambda: None)

    class Q:
        def __init__(self): self.t = None
        def table(self, n): self.t = n; return self
        def select(self, *_): return self
        def eq(self, *_): return self
        def limit(self, *_): return self
        def execute(self):
            r = types.SimpleNamespace()
            r.data = [{"firebase_uid": "fb-a"}, {"firebase_uid": "fb-b"}] if self.t == "user_firebase_uids" else [{"firebase_uid": "fb-a"}]
            return r

    monkeypatch.setattr(AB, "get_service_supabase_client", lambda: Q())
    out = fc.revoke_user_sessions("u1")
    assert set(deleted) == {"session:u1:web", "session:u1:mobile"} and out["device_sessions"] == 2
    assert sorted(revoked) == ["fb-a", "fb-b"] and out["firebase_uids"] == 2   # de-duplicated across both mappings


def test_revoke_never_raises(monkeypatch):
    import utils.auth_bridge as AB
    from utils import firebase_claims as fc

    def boom():
        raise RuntimeError("db down")

    monkeypatch.setattr(AB, "get_service_supabase_client", boom)
    assert fc.revoke_user_sessions("u1")["firebase_uids"] == 0


def test_store_url_falls_back_when_not_a_link(monkeypatch):
    """A bare package id in MOBILE_STORE_URL must not be handed to phones as a link."""
    from utils import client_gate

    monkeypatch.setenv("MOBILE_STORE_URL", "com.workfloww.lucidmobile")
    assert client_gate._store_url() == client_gate.DEFAULT_STORE_URL
    monkeypatch.setenv("MOBILE_STORE_URL", "https://example.test/app")
    assert client_gate._store_url() == "https://example.test/app"
    monkeypatch.delenv("MOBILE_STORE_URL")
    assert client_gate._store_url() == client_gate.DEFAULT_STORE_URL
