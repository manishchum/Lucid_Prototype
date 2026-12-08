"""Signed identity claims: signer, simulated database verification (attack cases) and client cache refresh."""
import base64
import hashlib
import hmac
import re
import time
from pathlib import Path

import pytest

from utils import identity_claims as ic
from utils import supabase_client as sc

U = "11111111-2222-3333-4444-555555555555"
C = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SECRETS = {"k1": "secret-one", "k2": "secret-two"}


def verify(header, secrets=SECRETS, now=None, accept_unsigned=False):
    """Line-by-line Python mirror of private.verified_claims() in the migration (the simulation)."""
    now = int(now if now is not None else time.time())
    try:
        parts = (header or "").split(".")
        if len(parts) != 6 or parts[0] != "v1":
            return None
        kid, exp = parts[1], int(parts[4])
        if exp < now or exp > now + 86400:
            return None
        secret = secrets.get(kid)
        if secret is None:
            return None
        msg = ".".join(parts[:5])
        expected = base64.urlsafe_b64encode(hmac.new(secret.encode(), msg.encode(), hashlib.sha256).digest()).decode().rstrip("=")
        if hashlib.sha256(expected.encode()).digest() != hashlib.sha256(parts[5].encode()).digest():
            return None
        import uuid
        return (str(uuid.UUID(parts[2])), str(uuid.UUID(parts[3])) if parts[3] else None)
    except Exception:
        return None


def sign(user=U, company=C, secret="secret-one", kid="k1", **kw):
    return ic.sign_identity_claim(user, company, secret=secret, kid=kid, **kw)[0]


# ---------- the legitimate path ----------
def test_valid_claim_verifies_to_the_signed_identity():
    assert verify(sign()) == (U, C)


def test_claim_without_company_verifies_with_none_company():
    assert verify(sign(company=None)) == (U, None)


def test_key_rotation_both_keys_verify():
    assert verify(sign(secret="secret-two", kid="k2")) == (U, C)
    assert verify(sign(secret="secret-one", kid="k1")) == (U, C)


# ---------- attacks the database must reject ----------
def test_forged_signature_rejected():
    assert verify(sign(secret="attacker-guess")) is None


def test_changed_user_or_company_rejected():
    h = sign()
    other = "99999999-2222-3333-4444-555555555555"
    assert verify(h.replace(U, other)) is None
    assert verify(h.replace(C, "bbbbbbbb-bbbb-cccc-dddd-eeeeeeeeeeee")) is None


def test_expired_claim_rejected():
    assert verify(sign(now=time.time() - 3600, ttl_seconds=60)) is None


def test_overlong_claim_rejected():
    assert verify(sign(ttl_seconds=3 * 86400)) is None


def test_unknown_key_rejected():
    assert verify(sign(secret="x", kid="k9")) is None


@pytest.mark.parametrize("bad", ["", None, "garbage", "v2.k1.a.b.1.sig", "v1.k1." + U, U, "v1.k1.not-a-uuid." + C + ".9999999999.sig"])
def test_malformed_headers_rejected(bad):
    assert verify(bad) is None


def test_raw_unsigned_identity_is_not_a_claim():
    """The old attack: only x-user-id / x-company-id. No x-lucid-claims => no verified identity."""
    assert verify(None) is None


# ---------- signer input validation ----------
@pytest.mark.parametrize("kwargs", [
    {"user_id": "", "company_id": C},
    {"user_id": "a.b", "company_id": C},
    {"user_id": U, "company_id": "c.d"},
])
def test_signer_rejects_bad_identity(kwargs):
    with pytest.raises(ValueError):
        ic.sign_identity_claim(**kwargs, secret="s", kid="k1")


def test_signer_rejects_bad_kid_and_empty_secret():
    with pytest.raises(ValueError):
        ic.sign_identity_claim(U, C, secret="s", kid="k.1")
    with pytest.raises(ValueError):
        ic.sign_identity_claim(U, C, secret="", kid="k1")


# ---------- configuration ----------
def test_build_header_needs_secret_and_user(monkeypatch):
    monkeypatch.delenv("SUPABASE_CLAIMS_SECRET", raising=False)
    assert ic.build_claims_header(U, C) is None            # not configured -> legacy headers only
    monkeypatch.setenv("SUPABASE_CLAIMS_SECRET", "secret-one")
    monkeypatch.setenv("SUPABASE_CLAIMS_KID", "k1")
    assert ic.build_claims_header(None, C) is None
    value, exp = ic.build_claims_header(U, C)
    assert verify(value) == (U, C) and exp > time.time()


# ---------- user-scoped client cache ----------
class FakeOptions:
    def __init__(self, headers=None): self.headers = headers


@pytest.fixture
def client_env(monkeypatch):
    built = []
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_URL", "https://example.invalid")
    monkeypatch.setenv("NEXT_PUBLIC_SUPABASE_ANON_KEY", "anon-placeholder")
    monkeypatch.setenv("SUPABASE_CLAIMS_SECRET", "secret-one")
    monkeypatch.setenv("SUPABASE_CLAIMS_KID", "k1")
    monkeypatch.setattr(sc, "SyncClientOptions", FakeOptions)
    monkeypatch.setattr(sc, "create_client", lambda url, key, options=None: built.append(options.headers) or object())
    sc._user_client_cache.clear()
    return built


def test_client_sends_signed_claim_and_legacy_headers(client_env):
    sc.get_user_supabase_client(U, C)
    h = client_env[0]
    assert h["x-user-id"] == U and h["x-company-id"] == C            # legacy, kept for the transition
    assert verify(h["x-lucid-claims"]) == (U, C)


def test_client_is_cached_then_rebuilt_before_claim_expires(client_env, monkeypatch):
    a = sc.get_user_supabase_client(U, C)
    assert sc.get_user_supabase_client(U, C) is a and len(client_env) == 1       # cached
    real = time.time()
    monkeypatch.setattr(sc.time, "time", lambda: real + ic.CLAIMS_TTL_SECONDS - 60)   # inside refresh margin
    b = sc.get_user_supabase_client(U, C)
    assert b is not a and len(client_env) == 2
    assert verify(client_env[1]["x-lucid-claims"], now=real + ic.CLAIMS_TTL_SECONDS - 60) == (U, C)


def test_client_without_secret_still_works_and_is_cached_forever(client_env, monkeypatch):
    monkeypatch.delenv("SUPABASE_CLAIMS_SECRET")
    a = sc.get_user_supabase_client(U, C)
    assert "x-lucid-claims" not in client_env[0]
    real = time.time()
    monkeypatch.setattr(sc.time, "time", lambda: real + 10 ** 6)
    assert sc.get_user_supabase_client(U, C) is a


# ---------- migration file stays in step with the signer ----------
def test_migration_uses_the_same_message_format_and_encoding():
    sql = (Path(__file__).resolve().parents[1] / "migrations" / "20261209_01_signed_identity_claims.sql").read_text(encoding="utf-8")
    assert "'v1.' || v_kid || '.' || v_parts[3] || '.' || v_parts[4] || '.' || v_parts[5]" in sql
    assert "translate(" in sql and "'+/', '-_'" in sql and "rtrim(" in sql and "'sha256'" in sql
    assert "x-lucid-claims" in sql and "lucid_claims_" in sql
    assert re.search(r"v_exp > v_now \+ 86400", sql)
    assert "create_secret(" not in re.sub(r"(?m)^--.*$", "", sql)   # no secret is created or embedded by the migration itself
