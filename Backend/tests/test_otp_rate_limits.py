"""OTP limits: trustworthy caller IP, per-phone daily cap, shared SMS cap, review-number guess limit."""
import asyncio
import os
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import BackgroundTasks, HTTPException

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from routes import auth  # noqa: E402
from utils import otp_service, redis_limiter  # noqa: E402

CLOUDFLARE = "104.16.0.10"
CALLER = "203.0.113.7"
REVIEW = "+15550109999"


class _Redis:
    def __init__(self):
        self.data, self.ttls = {}, {}

    def get(self, k):
        return self.data.get(k)

    def setex(self, k, ttl, v):
        self.data[k], self.ttls[k] = v, ttl

    def incr(self, k):
        self.data[k] = int(self.data.get(k, 0)) + 1
        return self.data[k]

    def expire(self, k, ttl):
        self.ttls[k] = ttl

    def ttl(self, k):
        return self.ttls.get(k, -1) if k in self.data else -2

    def delete(self, k):
        self.data.pop(k, None)

    def exists(self, k):
        return k in self.data

    def set(self, k, v, ex=None, nx=False):
        if not (nx and k in self.data):
            self.data[k], self.ttls[k] = v, ex

    def pipeline(self):
        """MULTI/EXEC: queued commands run together on execute()."""
        queued, store = [], self

        class _Pipe:
            def __getattr__(self, name):
                return lambda *a, **kw: queued.append((name, a, kw))

            def execute(self):
                return [getattr(store, name)(*a, **kw) for name, a, kw in queued]

        return _Pipe()


@pytest.fixture
def redis(monkeypatch):
    fake = _Redis()
    monkeypatch.setattr(otp_service, "redis_client", fake)
    monkeypatch.setattr(redis_limiter, "redis_client", fake)
    monkeypatch.setattr(auth, "redis_client", fake)
    return fake


def _request(headers, host="10.0.0.1"):
    return SimpleNamespace(headers=headers, client=SimpleNamespace(host=host))


@pytest.mark.parametrize("headers,expected", [
    # through Cloudflare: believe its visitor header
    ({"x-forwarded-for": f"{CALLER}, {CLOUDFLARE}", "cf-connecting-ip": CALLER}, CALLER),
    # straight to the server with a made-up Cloudflare header: ignore it
    ({"x-forwarded-for": CALLER, "cf-connecting-ip": "1.2.3.4"}, CALLER),
    # made-up first entry in the forwarded list: only the last one counts
    ({"x-forwarded-for": f"1.2.3.4, {CALLER}"}, CALLER),
    ({"x-real-ip": "1.2.3.4", "x-forwarded-for": CALLER}, CALLER),
])
def test_caller_ip_cannot_be_chosen_by_the_caller(headers, expected):
    assert redis_limiter.get_client_ip(_request(headers)) == expected


def test_ip_limits():
    limits = redis_limiter.LIMITS
    assert (limits["auth-send-otp"]["limit"], limits["auth-send-otp"]["window"]) == (30, 60)
    assert (limits["auth-send-otp-window"]["limit"], limits["auth-send-otp-window"]["window"]) == (100, 1800)
    assert limits["auth-verify-otp"]["limit"] == 60
    assert limits["auth-send-otp-global"]["limit"] == 60


def test_a_number_gets_at_most_15_codes_a_day(redis):
    phone = "+919876543210"
    for _ in range(15):
        assert otp_service.check_daily_limit(phone)[0] is False
        otp_service.generate_and_store_otp(phone)
    assert otp_service.check_daily_limit(phone)[0] is True


def test_alert_once_when_daily_sms_volume_is_high(redis, monkeypatch):
    errors = []
    monkeypatch.setattr(otp_service.logger, "error", lambda msg, *a: errors.append(msg))
    monkeypatch.setattr(otp_service, "DAILY_SMS_ALERT", 3)
    for i in range(5):
        otp_service.generate_and_store_otp(f"+9198765432{i:02d}")
    assert len(errors) == 1


def _review_env(monkeypatch):
    monkeypatch.setenv("APPLE_REVIEW_MODE", "true")
    monkeypatch.setenv("APPLE_REVIEW_PHONE", REVIEW)
    monkeypatch.setenv("APPLE_REVIEW_OTP", "123456")


def test_review_number_locks_after_5_wrong_guesses(redis, monkeypatch):
    _review_env(monkeypatch)
    for _ in range(5):
        assert otp_service.verify_apple_review_otp(REVIEW, "000000") == (False, "INVALID_CODE")
    assert otp_service.verify_apple_review_otp(REVIEW, "123456") == (False, "MAX_ATTEMPTS_EXCEEDED")


def test_review_number_correct_code_keeps_working(redis, monkeypatch):
    _review_env(monkeypatch)
    for _ in range(30):
        assert otp_service.verify_apple_review_otp(REVIEW, "123456") == (True, "SUCCESS")


def _send(redis, registered=True):
    row = {"user_id": "u", "is_active": True, "company_id": "c", "company": {"is_company_active": True}}
    chain = MagicMock()
    chain.select.return_value = chain.eq.return_value = chain.limit.return_value = chain
    chain.execute.return_value = SimpleNamespace(data=[row] if registered else [])
    client = MagicMock()
    client.table.return_value = chain
    with patch("routes.auth.get_service_supabase_client", return_value=client), \
         patch("routes.auth.set_cache"), \
         patch("routes.auth.dispatch_sms_otp", new=AsyncMock()) as sms:
        try:
            asyncio.run(auth.send_otp(auth.SendOTPRequest(phone="+919800000001"), BackgroundTasks(),
                                      _request({"x-forwarded-for": CALLER})))
        except HTTPException as e:
            return e.status_code, sms
    return 200, sms


def test_shared_sms_cap_stops_sending(redis):
    redis.data["ratelimit:all:auth-send-otp-global"] = 60
    redis.ttls["ratelimit:all:auth-send-otp-global"] = 30
    status, sms = _send(redis)
    assert status == 429
    sms.assert_not_awaited()


def test_unknown_numbers_do_not_use_up_the_shared_cap(redis):
    status, _ = _send(redis, registered=False)
    assert status == 404 and "ratelimit:all:auth-send-otp-global" not in redis.data


def test_counters_get_their_expiry_even_if_expire_is_lost(redis, monkeypatch):
    def dropped(*_):
        raise ConnectionError("dropped")

    monkeypatch.setattr(redis, "expire", dropped)
    _review_env(monkeypatch)
    otp_service.verify_apple_review_otp(REVIEW, "000000")
    otp_service.count_ip_daily("+919800000001", CALLER)
    otp_service.generate_and_store_otp("+919800000001")
    otp_service.verify_otp_code("+919800000001", "0")
    counters = [k for k in redis.data if not k.startswith(("otp:", "otp_cooldown:"))]
    assert len(counters) == 6 and all(redis.ttl(k) > 0 for k in counters)


@pytest.mark.parametrize("key,limit,window,check", [
    ("otp_hourly:+919800000001", 5, 1800, lambda: otp_service.check_window_limit("+919800000001")[1]),
    ("otp_daily:+919800000001", 15, 86400, lambda: otp_service.check_daily_limit("+919800000001")[1]),
    (f"otp_ip_daily:{CALLER}:+919800000001", 10, 86400,
     lambda: otp_service.check_ip_daily_limit("+919800000001", CALLER)[1]),
    (f"otp_review_wrong:{REVIEW}", 5, 1800, lambda: otp_service.verify_apple_review_otp(REVIEW, "123456")),
])
def test_a_counter_already_stuck_without_expiry_gets_one(redis, monkeypatch, key, limit, window, check):
    _review_env(monkeypatch)
    redis.data[key] = limit
    check()
    assert redis.ttl(key) == window


NUMBER = "+919800000001"
OTHER_CALLER = "203.0.113.99"


def _send_from(redis, ip):
    """One OTP request for NUMBER from `ip`, past the 30s cooldown and the 30-minute limit."""
    redis.delete(f"otp_cooldown:{NUMBER}")
    redis.delete(f"otp_hourly:{NUMBER}")
    row = {"user_id": "u", "is_active": True, "company_id": "c", "company": {"is_company_active": True}}
    chain = MagicMock()
    chain.select.return_value = chain.eq.return_value = chain.limit.return_value = chain
    chain.execute.return_value = SimpleNamespace(data=[row])
    client = MagicMock()
    client.table.return_value = chain
    with patch("routes.auth.get_service_supabase_client", return_value=client), \
         patch("routes.auth.set_cache"), \
         patch("routes.auth.dispatch_sms_otp", new=AsyncMock()):
        try:
            asyncio.run(auth.send_otp(auth.SendOTPRequest(phone=NUMBER), BackgroundTasks(),
                                      _request({"x-forwarded-for": ip})))
        except HTTPException as e:
            return e.status_code
    return 200


def test_one_ip_gets_at_most_10_codes_a_day_for_a_number(redis):
    assert [_send_from(redis, CALLER) for _ in range(10)] == [200] * 10
    assert _send_from(redis, CALLER) == 429
    # one source cannot use up the number's 15: the owner still gets codes from another network
    assert [_send_from(redis, OTHER_CALLER) for _ in range(5)] == [200] * 5
    assert _send_from(redis, OTHER_CALLER) == 429


def test_successful_login_resets_the_daily_counts(redis):
    for _ in range(10):
        _send_from(redis, CALLER)
    otp_service.reset_daily_counts(NUMBER, CALLER)
    assert _send_from(redis, CALLER) == 200
    assert int(redis.data[f"otp_daily:{NUMBER}"]) == 1


def test_verify_resets_counts_only_when_the_code_is_right(redis):
    _send_from(redis, CALLER)
    code = redis.data[f"otp:{NUMBER}"]
    wrong = "000000" if code != "000000" else "111111"

    def verify(otp):
        with patch("routes.auth.reset_daily_counts") as reset:
            try:
                asyncio.run(auth.verify_otp(auth.VerifyOTPRequest(phone=NUMBER, otp=otp), BackgroundTasks(),
                                            _request({"x-forwarded-for": CALLER})))
            except Exception:
                pass  # the rest of sign-in needs Firebase and the database; only the reset matters here
        return reset

    verify(wrong).assert_not_called()
    verify(code).assert_called_once_with(NUMBER, CALLER)
