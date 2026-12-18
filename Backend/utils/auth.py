
import base64
import json
import os
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple
from datetime import datetime

from fastapi import Depends, Header, HTTPException, Request
from utils.auth_bridge import (
	BridgeConfigurationError,
	BridgeResolutionError,
	log_bridge_event,
	resolve_user_context_from_claims,
)
from utils.supabase_client import supabase
from utils.auth_bridge import get_service_supabase_client
import uuid as _uuid
from httpx import RemoteProtocolError, TransportError
from utils.redis_client import redis_client

_DEVICE_SESSION_L1_CACHE: Dict[str, Tuple[float, str]] = {}

def invalidate_device_session_l1(user_id: str, platform: Optional[str] = None) -> None:
    if not user_id:
        return
    u_str = str(user_id)
    if platform:
        p = "mobile" if platform.lower() == "mobile" else "web"
        _DEVICE_SESSION_L1_CACHE.pop(f"session:{u_str}:{p}", None)
    else:
        _DEVICE_SESSION_L1_CACHE.pop(f"session:{u_str}:web", None)
        _DEVICE_SESSION_L1_CACHE.pop(f"session:{u_str}:mobile", None)


@dataclass
class RequestAuth:
	user_id: Optional[str]
	email: Optional[str]
	source: str
	claims: Optional[Dict[str, Any]] = None
	company_id: Optional[str] = None


def _extract_bearer_token(authorization: Optional[str]) -> Optional[str]:
	if not authorization:
		return None

	parts = authorization.strip().split(" ", 1)
	if len(parts) != 2:
		return None

	scheme, token = parts[0].lower(), parts[1].strip()
	if scheme != "bearer" or not token:
		return None

	return token


def _ensure_firebase_admin_initialized() -> None:
	try:
		import firebase_admin
		from firebase_admin import credentials
	except Exception as exc:  # pragma: no cover - import guard
		raise HTTPException(
			status_code=500,
			detail="firebase-admin is not installed on backend",
		) from exc

	if firebase_admin._apps:
		return

	service_account_b64 = os.getenv("FIREBASE_ADMIN_KEY")
	service_account_json = os.getenv("FIREBASE_SERVICE_ACCOUNT_JSON")
	service_account_file = os.getenv("FIREBASE_SERVICE_ACCOUNT_FILE") or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")

	try:
		if service_account_b64:
			decoded_json = base64.b64decode(service_account_b64).decode("utf-8")
			cert_payload = json.loads(decoded_json)
			cred = credentials.Certificate(cert_payload)
			firebase_admin.initialize_app(cred)
			print("[auth init] Firebase Admin initialized using source=FIREBASE_ADMIN_KEY(base64)")
			return

		if service_account_json:
			cert_payload = json.loads(service_account_json)
			cred = credentials.Certificate(cert_payload)
			firebase_admin.initialize_app(cred)
			print("[auth init] Firebase Admin initialized using source=FIREBASE_SERVICE_ACCOUNT_JSON")
			return

		if service_account_file:
			cred = credentials.Certificate(service_account_file)
			firebase_admin.initialize_app(cred)
			print("[auth init] Firebase Admin initialized using source=FIREBASE_SERVICE_ACCOUNT_FILE/GOOGLE_APPLICATION_CREDENTIALS")
			return

		# Fallback to application default credentials when running in managed envs.
		firebase_admin.initialize_app()
		print("[auth init] Firebase Admin initialized using source=ApplicationDefaultCredentials")
	except Exception as exc:
		raise HTTPException(
			status_code=500,
			detail="Firebase Admin SDK initialization failed",
		) from exc


def _verify_firebase_token(token: str) -> Dict[str, Any]:
	_ensure_firebase_admin_initialized()

	from firebase_admin import auth as firebase_auth

	try:
		# Allow a small clock skew to avoid false negatives when local time drifts slightly.
		return firebase_auth.verify_id_token(token, clock_skew_seconds=60)
	except Exception as exc:
		raise HTTPException(status_code=401, detail="Invalid or expired bearer token") from exc


VERIFIER_KEY = "_verified_by"
VERIFIER_SHARED_SECRET = "shared_secret"
VERIFIER_FIREBASE = "firebase"


def _verify_token(token: str) -> Dict[str, Any]:
	# Phase 3c: AUTH_ACCEPT_BACKEND_TOKENS=false stops tokens minted by /api/auth/refresh working as a bearer.
	from utils.refresh_policy import backend_tokens_accepted
	if backend_tokens_accepted():
		try:
			from utils.auth_bridge import decode_supabase_access_token
			claims = decode_supabase_access_token(token, verify=True)
			# Server-side marker, set AFTER verification (overwrites any same-named claim inside the token):
			# which verifier accepted the token. utils/refresh_policy.py decides on this, never on `iss`.
			claims[VERIFIER_KEY] = VERIFIER_SHARED_SECRET
			return claims
		except Exception:
			pass
	claims = _verify_firebase_token(token)
	claims[VERIFIER_KEY] = VERIFIER_FIREBASE
	return claims



def _resolve_internal_user_context(
	email: Optional[str],
	fallback_user_id: str,
	claims: Optional[Dict[str, Any]] = None,
) -> Tuple[str, Optional[str]]:
	context = None

	# Preferred path: resolve app user via auth bridge from verified token claims.
	if claims:
		try:
			context = resolve_user_context_from_claims(claims, fail_fast=True)
		except BridgeConfigurationError as exc:
			raise HTTPException(status_code=500, detail=f"Bridge configuration failure: {exc}") from exc
		except BridgeResolutionError as exc:
			# print("Bridge Failed",{"email":email, "claims":claims})
			raise HTTPException(status_code=401, detail=f"Bridge user resolution failed: {exc}") from exc
	elif email:
		try:
			context = resolve_user_context_from_claims({"email": email}, fail_fast=False)
		except Exception as exc:
			print(f"[auth] Bridge user resolution by email failed: {exc}")

	if context and context.user_id:
		return str(context.user_id), str(context.company_id) if context.company_id else None

	# Legacy fallback: direct lookup by email in users table.
	if email:
		try:
			_admin_client = get_service_supabase_client()
			res = (
				_admin_client
				.table("users")
				.select("user_id, company_id")
				.eq("email", email)
				.maybe_single()
				.execute()
			)
			data = getattr(res, "data", None)
			if isinstance(data, dict) and data.get("user_id"):
				return str(data.get("user_id")), str(data.get("company_id")) if data.get("company_id") else None
		except Exception as exc:
			print(f"[auth] Fallback lookup by email failed: {exc}")

	return str(fallback_user_id or ""), None


def _resolve_internal_user_id(email: Optional[str], fallback_user_id: str) -> str:
	user_id, _ = _resolve_internal_user_context(email, fallback_user_id)
	return user_id


def _is_valid_uuid(val: str) -> bool:
	try:
		_uuid.UUID(str(val))
		return True
	except Exception:
		return False


def _build_request_auth_from_verified_claims(claims: Dict[str, Any], device_id: Optional[str] = None, path: Optional[str] = None) -> RequestAuth:
	token_user_id = claims.get("uid") or claims.get("user_id") or claims.get("sub")
	email = claims.get("email")
	# print("AUTH START",{"token_user_id": token_user_id, "email": email, "claims": claims})
	user_id, company_id = _resolve_internal_user_context(
		str(email) if email else None,
		str(token_user_id) if token_user_id else "",
		claims,
	)
	
	# print("AUTH RESOLVED",{"user_id": user_id, "company_id": company_id})

	if not user_id or (token_user_id and str(user_id) == str(token_user_id) and not _is_valid_uuid(str(user_id))):
		raise HTTPException(status_code=401, detail="Authenticated Firebase user is not linked to an app user")


	log_bridge_event(
		"auth_context_resolved",
		firebase_uid=str(token_user_id) if token_user_id else None,
		app_user_id=str(user_id),
		company_id=company_id,
		token_exp=claims.get("exp"),
		source="firebase",
	)

	auth_result = RequestAuth(
		user_id=str(user_id),
		email=str(email) if email else None,
		source="firebase",
		claims=claims,
		company_id=str(company_id) if company_id else None,
	)

	# Phase 3a backstop: the HTTP middleware applies this too, but every verifying path ends up here (WebSockets
	# included), so a request that reaches a route by another door is stopped the same way. `path` None = not an HTTP
	# route (a WebSocket), where nothing is exempt.
	from utils.password_policy import assert_password_gate
	assert_password_gate(auth_result.user_id, path if path is not None else "/__websocket__")

	from utils.supabase_client import set_current_user_context
	set_current_user_context(
		user_id=auth_result.user_id,
		company_id=auth_result.company_id,
		email=auth_result.email,
	)

	return auth_result

def resolve_platform(x_platform: Optional[str] = None, user_agent: Optional[str] = None) -> str:
	if x_platform and isinstance(x_platform, str):
		plat = x_platform.strip().lower()
		if "mobile" in plat:
			return "mobile"
		if "web" in plat or "desktop" in plat:
			return "web"

	if user_agent and isinstance(user_agent, str):
		ua = user_agent.lower()
		mobile_indicators = ("okhttp", "expo", "cfnetwork", "darwin", "mobile", "android", "iphone", "ipad")
		if any(ind in ua for ind in mobile_indicators):
			return "mobile"

	return "web"


def _get_session_ttl(platform: Optional[str] = None) -> int:
	norm = "mobile" if platform and platform.lower() == "mobile" else "web"
	if norm == "mobile":
		return 60 * 60 * 24 * 30  # 30 days for mobile devices
	return 3600  # 1 hour sliding idle window for web

def validate_device_session(
    user_id: str,
    device_id: str,
    platform: str = "web",
    bypass_l1: bool = False,
):
    if not user_id or not device_id:
        return

    user_id_str = str(user_id)
    device_id_str = str(device_id)
    norm_platform = "mobile" if platform and platform.lower() == "mobile" else "web"
    session_key = f"session:{user_id_str}:{norm_platform}"

    # Fast Tier-0: In-Memory L1 Cache (< 0.001ms) - bypasses remote Redis network latency
    # Critical foreground/bootstrap callers (like /api/auth/me) pass bypass_l1=True to verify Redis directly.
    import time
    now_ts = time.time()
    if not bypass_l1:
        l1_entry = _DEVICE_SESSION_L1_CACHE.get(session_key)
        if l1_entry and (now_ts - l1_entry[0] < 15.0):
            if l1_entry[1] == device_id_str:
                return  # Fast path valid session

    try:
        existing_device = redis_client.get(session_key)
    except Exception as e:
        print("REDIS VALIDATION WARNING:", e)
        return

    # Check for legacy unpartitioned session if not yet migrated
    if existing_device is None:
        try:
            legacy_key = f"session:{user_id_str}"
            legacy_device = redis_client.get(legacy_key)
            if legacy_device:
                existing_device = legacy_device
                # Migrate to partitioned key and clean up legacy
                redis_client.set(session_key, existing_device, ex=_get_session_ttl(norm_platform))
                redis_client.delete(legacy_key)
        except Exception as e:
            print("REDIS MIGRATION WARNING:", e)

    # LOOPHOLE FIX: If session does not exist in Redis, the session has expired due to inactivity
    # or was revoked/logged out. Do NOT re-create the key! Raise 401 Session_Expired so the client logs out.
    if existing_device is None:
        _DEVICE_SESSION_L1_CACHE.pop(session_key, None)
        print(f"[AUTH 401] Session_Expired for {session_key} (device_id={device_id_str})")
        raise HTTPException(
            status_code=401,
            detail="Session_Expired",
        )

    existing_device_str = str(existing_device)

    # Same device
    if existing_device_str == device_id_str:
        _DEVICE_SESSION_L1_CACHE[session_key] = (now_ts, device_id_str)
        try:
            redis_client.expire(
                session_key,
                _get_session_ttl(norm_platform),
            )
        except Exception:
            pass
        return

    # Different device
    _DEVICE_SESSION_L1_CACHE.pop(session_key, None)
    print(f"[AUTH 401] Session_Replaced for {session_key}: expected={existing_device_str}, got={device_id_str}")
    raise HTTPException(
        status_code=401,
        detail="Session_Replaced",
    )


_DEVICE_REGISTRATION_PATHS = ("/api/auth/session", "/api/auth/me")


def _check_device(request, user_id, x_device_id, x_register_session, platform) -> None:
	"""Device-session binding for bearer-authenticated requests.

	Legacy (default): validated only when the client sends X-Device-ID, and X-Register-Session: true skips it on any
	route, so a stolen bearer token that simply omits the header was never bound to a device.
	Strict mode: X-Device-ID is REQUIRED (401 Device_Required) and the registration skip is honoured only on the two
	routes that really register a session (/api/auth/session, /api/auth/me). Worker identities are not users and
	are not routed through here."""
	if strict_identity_enabled():
		path = getattr(getattr(request, "url", None), "path", "") if request is not None else ""
		if x_register_session == "true" and path in _DEVICE_REGISTRATION_PATHS:
			return
		if not x_device_id or not isinstance(x_device_id, str):
			raise HTTPException(status_code=401, detail="Device_Required")
		validate_device_session(str(user_id), str(x_device_id), platform=platform)
		return
	if x_device_id and isinstance(x_device_id, str) and x_register_session != "true":
		validate_device_session(str(user_id), str(x_device_id), platform=platform)

def get_request_auth_optional(
	request: Request = None,
	authorization: Optional[str] = Header(None, alias="Authorization"),
	x_user_id: Optional[str] = Header(None, alias="X-User-ID"),
	x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
	x_platform: Optional[str] = Header(None, alias="X-Platform"),
	user_agent: Optional[str] = Header(None, alias="User-Agent"),
	x_register_session: Optional[str] = Header(None, alias="X-Register-Session"),
) -> RequestAuth:
	platform = resolve_platform(
		x_platform or (request.headers.get("X-Platform") if request else None),
		user_agent or (request.headers.get("User-Agent") if request else None),
	)
	# 1. Fast path: reuse already-verified auth context from middleware
	if request and hasattr(request, "state") and getattr(request.state, "auth_ctx", None):
		cached_auth: RequestAuth = request.state.auth_ctx
		_check_device(request, cached_auth.user_id, x_device_id, x_register_session, platform)
		return cached_auth

	token = _extract_bearer_token(authorization)

	if token:
		try:
			claims = _verify_token(token)
			auth_ctx = _build_request_auth_from_verified_claims(claims, x_device_id if isinstance(x_device_id, str) else None, path=request.url.path if request is not None else None)
			print(
				f"[auth optional] Bearer verified successfully; "
				f"uid={claims.get('uid') or claims.get('user_id') or claims.get('sub')}; "
				f"resolved_user_id={auth_ctx.user_id}"
			)
			_check_device(request, auth_ctx.user_id, x_device_id, x_register_session, platform)
			return auth_ctx
		except HTTPException as exc:
			if exc.detail in ("Session_Replaced", "Session_Expired"):
				raise exc
			if exc.detail == "Authenticated Firebase user is not linked to an app user":
				raise exc
			if isinstance(exc.detail, str) and exc.detail.startswith("Bridge"):
				raise
			cause = exc.__cause__
			cause_msg = str(cause) if cause else exc.detail
			if exc.status_code == 401:
				print(f"[auth optional] Bearer verification failed (401), falling back to X-User-ID: {exc.detail}; cause={cause_msg}")
			else:
				print(f"[auth optional] Firebase verification infrastructure issue, falling back to X-User-ID: {exc.detail}; cause={cause_msg}")
			# Optional mode stays backward-compatible:
			# if bearer verification fails, fall through to legacy header.
		except Exception as exc:
			# Catch any other exceptions (e.g., Firebase SDK not available, network errors)
			print(f"[auth optional] Firebase verification exception, falling back to X-User-ID: {str(exc)}")

	# Strict mode: the legacy bare X-User-ID is never an identity (it used to be accepted even after a bearer
	# token failed verification, i.e. full impersonation by anyone who knew a user id).
	if x_user_id and isinstance(x_user_id, str) and not strict_identity_enabled():
		# Try resolving legacy firebase_uid -> internal user_id (UUID) so
		# downstream DB queries that expect UUIDs don't fail.
		def _is_uuid(val: str) -> bool:
			try:
				_uuid.UUID(str(val))
				return True
			except Exception:
				return False

		def _resolve_firebase_uid_to_user_id(val: str) -> str:
			if _is_uuid(val):
				return val
			try:
				_admin_client = get_service_supabase_client()
				# NEW: lookup through mapping table first
				mapping_resp = (
					_admin_client
					.table("user_firebase_uids")
					.select("user_id")
					.eq("firebase_uid", val)
					.maybe_single()
					.execute()
				)

				mapping_data = getattr(mapping_resp, "data", None)

				if isinstance(mapping_data, dict) and mapping_data.get("user_id"):
					return str(mapping_data.get("user_id"))

				# Fallback to legacy users.firebase_uid
				resp = (
					_admin_client
					.table("users")
					.select("user_id")
					.eq("firebase_uid", val)
					.maybe_single()
					.execute()
				)

				data = getattr(resp, "data", None)

				if isinstance(data, dict) and data.get("user_id"):
					return str(data.get("user_id"))

			except Exception as e:
				print(f"[auth] firebase_uid lookup failed: {e}")
			return val

		resolved = _resolve_firebase_uid_to_user_id(x_user_id)
		print(f"[auth optional] Using X-User-ID fallback; x_user_id={x_user_id}; resolved_user_id={resolved}")
		auth_result = RequestAuth(user_id=resolved, email=None, source="legacy-x-user-id", claims=None)
		if resolved:
			from utils.supabase_client import set_current_user_context
			set_current_user_context(user_id=resolved)
		return auth_result

	return RequestAuth(user_id=None, email=None, source="anonymous", claims=None)


def get_request_auth_required(
	request: Request = None,
	authorization: Optional[str] = Header(None, alias="Authorization"),
 	x_device_id=Header(None, alias="X-Device-ID"),
	x_platform: Optional[str] = Header(None, alias="X-Platform"),
	user_agent: Optional[str] = Header(None, alias="User-Agent"),
	x_worker_token: Optional[str] = Header(None, alias="X-Worker-Internal-Token"),
	x_user_id: Optional[str] = Header(None, alias="X-User-ID"),
	x_company_id: Optional[str] = Header(None, alias="X-Company-ID"),
	x_register_session: Optional[str] = Header(None, alias="X-Register-Session"),
) -> RequestAuth:
	platform = resolve_platform(
		x_platform or (request.headers.get("X-Platform") if request else None),
		user_agent or (request.headers.get("User-Agent") if request else None),
	)
	if x_worker_token and isinstance(x_worker_token, str):
		expected_worker_token = os.getenv("AI_GATEWAY_INTERNAL_TOKEN")
		if expected_worker_token and x_worker_token == expected_worker_token:
			if not x_user_id or not x_company_id:
				raise HTTPException(
					status_code=401,
					detail="Worker authentication requires X-User-ID and X-Company-ID",
				)
			auth_result = RequestAuth(
				user_id=str(x_user_id),
				email=None,
				source="internal-worker",
				claims=None,
				company_id=str(x_company_id),
			)
			from utils.supabase_client import set_current_user_context
			set_current_user_context(
				user_id=auth_result.user_id,
				company_id=auth_result.company_id,
			)
			return auth_result

	# 1. Fast path: reuse already-verified auth context from middleware
	if request and hasattr(request, "state") and getattr(request.state, "auth_ctx", None):
		cached_auth: RequestAuth = request.state.auth_ctx
		_check_device(request, cached_auth.user_id, x_device_id, x_register_session, platform)
		return cached_auth

	token = _extract_bearer_token(authorization)
	if not token:
		raise HTTPException(status_code=401, detail="Missing bearer token")

	claims = _verify_token(token)
	auth_ctx = _build_request_auth_from_verified_claims(claims, None, path=request.url.path if request is not None else None)
	_check_device(request, auth_ctx.user_id, x_device_id, x_register_session, platform)

	return auth_ctx
     

def strict_identity_enabled() -> bool:
	"""AUTH_STRICT_IDENTITY=true turns on the end state of the auth redesign: no anonymous access to routes that
	used to be open, and (later steps) no X-User-ID / X-Company-ID trust. Default off so existing web, mobile and
	worker clients keep working until they have been updated (see notes/AUTH_REDESIGN_PLAN.md)."""
	return os.getenv("AUTH_STRICT_IDENTITY", "false").strip().lower() in ("1", "true", "yes")


def get_request_auth_gradual(
	request: Request,
	authorization: Optional[str] = Header(None, alias="Authorization"),
	x_worker_token: Optional[str] = Header(None, alias="X-Worker-Internal-Token"),
	x_user_id: Optional[str] = Header(None, alias="X-User-ID"),
	x_company_id: Optional[str] = Header(None, alias="X-Company-ID"),
	x_device_id=Header(None, alias="X-Device-ID"),
	x_platform: Optional[str] = Header(None, alias="X-Platform"),
	user_agent: Optional[str] = Header(None, alias="User-Agent"),
	x_register_session: Optional[str] = Header(None, alias="X-Register-Session"),
) -> RequestAuth:
	"""Authentication for routes that used to be OPEN.

	A valid credential (Firebase bearer, or the internal worker token) always yields a real identity, so tenant
	checks can use it. With no/invalid credential: strict mode answers 401; otherwise the call is allowed as
	before but counted (utils/auth_telemetry.record_anonymous_access) so the remaining anonymous callers can be
	identified and fixed before strict mode is switched on.
	"""
	try:
		return get_request_auth_required(
			request=request,
			authorization=authorization,
			x_device_id=x_device_id,
			x_platform=x_platform,
			user_agent=user_agent,
			x_worker_token=x_worker_token,
			x_user_id=x_user_id,
			x_company_id=x_company_id,
			x_register_session=x_register_session,
		)
	except HTTPException as exc:
		if strict_identity_enabled():
			raise
		if exc.detail in ("Session_Replaced", "Session_Expired"):
			raise  # a real but displaced session keeps its existing behaviour
		try:
			from utils.auth_telemetry import record_anonymous_access
			record_anonymous_access(request, str(exc.detail))
		except Exception:
			pass
		return RequestAuth(user_id=None, email=None, source="anonymous-allowed", claims=None)


def require_cron_caller(
	request: Request,
	x_cron_secret: Optional[str] = Header(None, alias="X-Cron-Secret"),
) -> None:
	"""Guard for scheduler-triggered endpoints (/api/cron/*), which used to be open to the internet.

	CRON_SECRET configured: a WRONG secret is always 403. A MISSING secret is 403 in strict mode, otherwise the
	call is allowed as before but counted. CRON_SECRET not configured: strict mode answers 503 (fail closed),
	otherwise allowed and counted. Comparison is constant-time."""
	import hmac

	expected = os.getenv("CRON_SECRET", "")
	if expected and x_cron_secret:
		if hmac.compare_digest(x_cron_secret.encode(), expected.encode()):
			return
		raise HTTPException(status_code=403, detail="Invalid cron credential")
	if strict_identity_enabled():
		if not expected:
			raise HTTPException(status_code=503, detail="Cron endpoints are disabled until CRON_SECRET is configured")
		raise HTTPException(status_code=403, detail="Cron credential required")
	try:
		from utils.auth_telemetry import record_anonymous_access
		record_anonymous_access(request, "cron-without-secret")
	except Exception:
		pass


async def assert_company_access_if_known(auth_ctx: RequestAuth, company_id: Optional[str]) -> None:
	"""Tenant check for a company id taken from a path/query/body: when the caller is identified, it must be
	their own company (or a developer). Anonymous callers (only possible while strict mode is off) pass through."""
	if not auth_ctx or not auth_ctx.user_id or not company_id:
		return
	if auth_ctx.source == "internal-worker":
		if auth_ctx.company_id and str(auth_ctx.company_id) != str(company_id):
			raise HTTPException(status_code=403, detail="Access denied for this company")
		return
	from utils.db.permissions import check_company_access
	if not await check_company_access(auth_ctx.user_id, str(company_id)):
		raise HTTPException(status_code=403, detail="Access denied for this company")


async def resolve_acting_identity(
	auth_ctx: RequestAuth,
	body_user_id: Optional[str] = None,
	body_company_id: Optional[str] = None,
) -> Tuple[Optional[str], Optional[str]]:
	"""(user_id, company_id) a route may act and bill as.

	Identified caller: the user is ALWAYS the verified one (a user_id in the body is ignored). A company in the
	body is honoured only when the caller may act for it (their own, or a developer), otherwise 403; with no body
	company the caller's own is used. This replaces `company_id = body["company_id"]`, which let any user bill AI
	usage and attribute stored data to another tenant.
	Anonymous caller (only possible while AUTH_STRICT_IDENTITY is off): the legacy body values, as before."""
	if auth_ctx and auth_ctx.user_id:
		company = str(body_company_id) if body_company_id else (str(auth_ctx.company_id) if auth_ctx.company_id else None)
		if body_company_id and str(body_company_id) != str(auth_ctx.company_id or ""):
			await assert_company_access_if_known(auth_ctx, str(body_company_id))
		return str(auth_ctx.user_id), company
	return (str(body_user_id) if body_user_id else None), (str(body_company_id) if body_company_id else None)


async def assert_module_access_if_known(
	auth_ctx: RequestAuth,
	module_id: Optional[str] = None,
	processed_module_id: Optional[str] = None,
	any_id: Optional[str] = None,
) -> None:
	"""EVERY supplied id must belong to the caller's company (developers excepted).

	module_id           a sprint (training_modules.module_id)
	processed_module_id a processed module (resolved through its original sprint)
	any_id              an id the route itself accepts as EITHER kind (tts, gpt-video use `processed or legacy`):
	                    resolved both ways, exactly like the code that acts on it, and checked as whatever it is

	Each id is checked on its own, so pairing the caller's own id with someone else's cannot pass. For an
	identified caller: an id that matches nothing is denied (404), and a failed lookup is denied (503); there is
	no silent pass. Anonymous callers pass (only possible while AUTH_STRICT_IDENTITY is off)."""
	if not auth_ctx or not auth_ctx.user_id:
		return
	from utils.auth_bridge import get_service_supabase_client
	client = get_service_supabase_client()

	def sprint_company(mid):
		rows = client.table("training_modules").select("company_id").eq("module_id", mid).limit(1).execute().data or []
		return (True, rows[0].get("company_id")) if rows else (False, None)

	def processed_company(pid):
		pm = client.table("processed_modules").select("original_module_id").eq("processed_module_id", pid).limit(1).execute().data or []
		if not pm or not pm[0].get("original_module_id"):
			return (False, None)
		return sprint_company(pm[0]["original_module_id"])

	checks = []  # (label, [(found, company), ...]) - an id is "known" if ANY interpretation matches
	try:
		if module_id:
			checks.append(("module", [sprint_company(module_id)]))
		if processed_module_id:
			checks.append(("processed module", [processed_company(processed_module_id)]))
		if any_id:
			checks.append(("module", [processed_company(any_id), sprint_company(any_id)]))
	except Exception:
		raise HTTPException(status_code=503, detail="Could not verify access to this module")

	for label, interpretations in checks:
		matched = [company for found, company in interpretations if found]
		if not matched:
			raise HTTPException(status_code=404, detail=f"{label.capitalize()} not found")
		for company_id in matched:
			if not company_id:
				raise HTTPException(status_code=403, detail="Access denied for this module")
			await assert_company_access_if_known(auth_ctx, company_id)


def get_request_auth_jwt_required(
	request: Request = None,
	authorization: Optional[str] = Header(None, alias="Authorization"),
	x_device_id: Optional[str] = Header(None, alias="X-Device-ID"),
	x_platform: Optional[str] = Header(None, alias="X-Platform"),
	user_agent: Optional[str] = Header(None, alias="User-Agent"),
	x_register_session: Optional[str] = Header(None, alias="X-Register-Session"),
) -> RequestAuth:
	platform = resolve_platform(
		x_platform or (request.headers.get("X-Platform") if request else None),
		user_agent or (request.headers.get("User-Agent") if request else None),
	)
	# 1. Fast path: reuse already-verified auth context from middleware
	if request and hasattr(request, "state") and getattr(request.state, "auth_ctx", None):
		cached_auth: RequestAuth = request.state.auth_ctx
		_check_device(request, cached_auth.user_id, x_device_id, x_register_session, platform)
		return cached_auth

	token = _extract_bearer_token(authorization)
	if not token:
		raise HTTPException(status_code=401, detail="Missing bearer token")  
	claims = _verify_token(token)
	token_user_id = claims.get("uid") or claims.get("user_id") or claims.get("sub")
	email = claims.get("email")
	user_id, company_id = _resolve_internal_user_context(
		str(email) if email else None,
		str(token_user_id) if token_user_id else "",
		claims,
	)

	if not user_id or (token_user_id and str(user_id) == str(token_user_id) and not _is_valid_uuid(str(user_id))):
		raise HTTPException(status_code=401, detail="Authenticated Firebase user is not linked to an app user")

	log_bridge_event(
		"auth_context_resolved",
		firebase_uid=str(token_user_id) if token_user_id else None,
		app_user_id=str(user_id),
		company_id=company_id,
		token_exp=claims.get("exp"),
		source="firebase",
	)

	from utils.password_policy import assert_password_gate
	assert_password_gate(str(user_id), request.url.path if request is not None else "/__websocket__")

	_check_device(request, user_id, x_device_id, x_register_session, platform)

	auth_result = RequestAuth(
		user_id=str(user_id),
		email=str(email) if email else None,
		source="firebase",
		claims=claims,
		company_id=str(company_id) if company_id else None,
	)

	from utils.supabase_client import set_current_user_context
	set_current_user_context(
		user_id=auth_result.user_id,
		company_id=auth_result.company_id,
		email=auth_result.email,
	)

	return auth_result


def get_request_auth_jwt_required_from_request(request: Request) -> RequestAuth:
	authorization = request.headers.get("Authorization")
	x_device_id = request.headers.get("X-Device-ID")
	x_platform = request.headers.get("X-Platform")
	user_agent = request.headers.get("User-Agent")
	return get_request_auth_jwt_required(
		request=request,
		authorization=authorization,
		x_device_id=x_device_id,
		x_platform=x_platform,
		user_agent=user_agent,
	)


def get_request_auth_required_from_request(request: Request) -> RequestAuth:
	authorization = request.headers.get("Authorization")
	x_device_id = request.headers.get("X-Device-ID")
	x_platform = request.headers.get("X-Platform")
	user_agent = request.headers.get("User-Agent")
	return get_request_auth_required(
		request=request,
		authorization=authorization,
		x_device_id=x_device_id,
		x_platform=x_platform,
		user_agent=user_agent,
	)

async def get_effective_company_id(
	request: Request,
	x_company_id: Optional[str] = Header(None, alias="X-Company-ID"),
	auth_ctx: RequestAuth = Depends(get_request_auth_required)
) -> str:
	"""
	Resolve the effective company ID for multi-tenant requests.
	Validates X-Company-ID or path company_id override against developer/admin roles.
	If no override is provided or allowed, falls back to the user's home company.
	"""
	if not auth_ctx.user_id:
		raise HTTPException(status_code=401, detail="Unauthorized")

	requested_company_id = request.path_params.get("company_id") or x_company_id
	home_company_id = auth_ctx.company_id

	# Attempting to query fallback if missing from auth_ctx
	if not home_company_id:
		try:
			from utils.auth_bridge import get_service_supabase_client
			supabase = get_service_supabase_client()
			resp = supabase.table("users").select("company_id").eq("user_id", auth_ctx.user_id).single().execute()
			if resp.data and resp.data.get("company_id"):
				home_company_id = str(resp.data["company_id"])
		except Exception:
			pass

	from utils.supabase_client import set_current_user_context
	if auth_ctx.user_id and home_company_id:
		set_current_user_context(
			user_id=auth_ctx.user_id,
			company_id=home_company_id,
			email=auth_ctx.email,
		)

	# An active developer act-as session (utils/act_as.py) IS the company switch: it replaces the X-Company-ID /
	# path override. It is honoured only while the user is still a platform user (checked per claims version).
	from utils import act_as as _act_as
	session = _act_as.get_active_session(auth_ctx.user_id)
	if session and await _act_as.is_platform_user(auth_ctx.user_id):
		if not requested_company_id or str(requested_company_id) == str(session["company_id"]):
			set_current_user_context(
				user_id=auth_ctx.user_id,
				company_id=str(session["company_id"]),
				email=auth_ctx.email,
			)
			return str(session["company_id"])
	else:
		session = None

	if not requested_company_id:
		if not home_company_id:
			raise HTTPException(status_code=400, detail="User has no associated company and no override provided")
		return home_company_id

	if home_company_id and str(requested_company_id) == str(home_company_id):
		return home_company_id

	from utils.db.permissions import check_user_permission
	try:
		is_developer = await check_user_permission(auth_ctx.user_id, "developer")
	except Exception:
		is_developer = False

	if is_developer and strict_identity_enabled():
		# Strict mode: no header/path override at all. Cross-company work needs an act-as session for THAT company
		# (handled above), so reaching this line means there is none for the requested company.
		raise HTTPException(
			status_code=403,
			detail="Start an act-as session for this company first (POST /api/auth/act-as)",
		)

	if is_developer:
		set_current_user_context(
			user_id=auth_ctx.user_id,
			company_id=str(requested_company_id),
			email=auth_ctx.email,
		)
		return str(requested_company_id)

	# Forged or unauthorized override => constrain to actual company
	if home_company_id:
		return home_company_id

	raise HTTPException(status_code=403, detail="Not authorized to query this company")


async def require_company_admin(
	request: Request,
	x_company_id: Optional[str] = Header(None, alias="X-Company-ID"),
	auth_ctx: RequestAuth = Depends(get_request_auth_required),
	company_id: str = Depends(get_effective_company_id),
) -> str:
	"""Enforce that the authenticated user is a company admin or super admin for the target company.

	Rejects cross-company overrides unless the caller has developer/super-admin privileges.
	"""
	if not auth_ctx.user_id:
		raise HTTPException(status_code=401, detail="Unauthorized")

	from utils.db.permissions import check_user_permission

	requested_company_id = request.path_params.get("company_id") or x_company_id
	home_company_id = auth_ctx.company_id
	if requested_company_id and home_company_id and str(requested_company_id) != str(home_company_id):
		is_dev = await check_user_permission(auth_ctx.user_id, "developer")
		if not is_dev:
			raise HTTPException(
				status_code=403,
				detail="Forbidden: cross-company operation requires super-admin/developer privileges.",
			)

	is_admin = await check_user_permission(auth_ctx.user_id, "admin")
	if not is_admin:
		raise HTTPException(
			status_code=403,
			detail="Forbidden: company administrator or super administrator role is required.",
		)

	return company_id

def require_addon(addon_name):
	async def _verify_addon(company_id: str = Depends(get_effective_company_id)):
		from utils.redis_client import get_cache, set_cache
		cache_key = f"company_addons:{company_id}"
		
		# 1. Check Redis Cache
		cached_addons = get_cache(cache_key)
		if cached_addons is not None:
			addons = set(cached_addons)
		else:
			# 2. Fetch from DB if not cached
			from utils.auth_bridge import get_service_supabase_client
			supabase_client = get_service_supabase_client()
			resp = (
				supabase_client
				.table('companies')
				.select('subscription_addons')
				.eq('company_id', company_id)
				.maybe_single()
				.execute()
			)
			if not resp.data:
				raise HTTPException(status_code=403, detail="Company not found")
			
			addons = {
				str(addon).strip().lower()
				for addon in (resp.data.get('subscription_addons') or [])
			}
			set_cache(cache_key, list(addons), ttl=3600)  # Cache for 1 hour

		required_addons = (
			[addon_name]
			if isinstance(addon_name, str)
			else list(addon_name)
		)
		required_addons = [str(addon).strip().lower() for addon in required_addons]
		if not any(addon in addons for addon in required_addons):
			raise HTTPException(
				status_code=403,
				detail=f"Forbidden: one of {required_addons} addons is required."
			)
		
		return company_id
	return _verify_addon


@dataclass
class RoleplayContext:
	user_id: str
	company_id: str
	auth_ctx: RequestAuth


async def get_roleplay_context(
	auth_ctx: RequestAuth = Depends(get_request_auth_required),
	company_id: str = Depends(get_effective_company_id),
) -> RoleplayContext:
	from utils.supabase_client import set_current_user_context
	set_current_user_context(
		user_id=auth_ctx.user_id,
		company_id=company_id,
		email=auth_ctx.email,
	)
	return RoleplayContext(
		user_id=auth_ctx.user_id,
		company_id=company_id,
		auth_ctx=auth_ctx,
	)
def register_device_session(
    user_id: str,
    device_id: str,
    platform: str = "web",
):
    if not user_id or not device_id:
        return
    norm_platform = "mobile" if platform and platform.lower() == "mobile" else "web"
    import time
    session_key = f"session:{user_id}:{norm_platform}"
    _DEVICE_SESSION_L1_CACHE[session_key] = (time.time(), str(device_id))
    try:
        redis_client.set(
            session_key,
            str(device_id),
            ex=_get_session_ttl(norm_platform),
        )
        # Clean up legacy unpartitioned key if present
        try:
            redis_client.delete(f"session:{user_id}")
        except Exception:
            pass
    except Exception as e:
        print("REDIS REGISTER FAILED:", e)
        raise HTTPException(
            status_code=503,
            detail="Unable to register session"
        )
