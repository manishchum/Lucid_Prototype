from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import os
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote
import httpx

logger = logging.getLogger(__name__)

from .sanitizer import mask_phone_number, sanitize_provider_payload
from .schemas import (
    OutboundCampaignDetail,
    OutboundCampaignSummary,
    SarvamConnectionSummary,
    SarvamScheduleConfig,
)

MAX_SARVAM_PAGES = 50


class SarvamAPIError(Exception):
    """Base error for Sarvam API failures."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class SarvamConfigError(SarvamAPIError):
    def __init__(self, message: str = "Sarvam API configuration is incomplete."):
        super().__init__(message, status_code=503)


class SarvamAuthError(SarvamAPIError):
    def __init__(self, message: str = "Sarvam API authentication failed."):
        super().__init__(message, status_code=502)


class SarvamRateLimitError(SarvamAPIError):
    def __init__(self, message: str = "Sarvam API rate limit exceeded."):
        super().__init__(message, status_code=429)


class SarvamTimeoutError(SarvamAPIError):
    def __init__(self, message: str = "Sarvam API request timed out."):
        super().__init__(message, status_code=504)


def _mask_phone_number(phone: str) -> str:
    cleaned = (phone or "").strip()
    if len(cleaned) <= 4:
        return "****"
    return f"{'*' * (len(cleaned) - 4)}{cleaned[-4:]}"


class SarvamService:
    """Backend-only client for Sarvam Voice Agents & Scheduling REST APIs.

    Verified Sarvam endpoints (https://docs.sarvam.ai/api-reference/):
    - Auth header: X-API-Key
    - List campaigns: GET {base}/scheduling/v1/orgs/{org_id}/workspaces/{workspace_id}/campaigns
    - Get campaign:   GET {base}/scheduling/v1/orgs/{org_id}/workspaces/{workspace_id}/campaigns/{campaign_id}
    - List agents:    GET {base}/app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/apps
    - Get agent:      GET {base}/app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/apps/{app_id}
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        org_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_seconds: float = 15.0,
        max_retries: int = 2,
    ) -> None:
        import config as app_config

        self.api_key = (
            api_key
            if api_key is not None
            else (os.getenv("SARVAM_API_KEY") or getattr(app_config, "SARVAM_API_KEY", ""))
        ).strip()
        self.org_id = (
            org_id
            if org_id is not None
            else (os.getenv("SARVAM_ORG_ID") or getattr(app_config, "SARVAM_ORG_ID", ""))
        ).strip()
        self.workspace_id = (
            workspace_id
            if workspace_id is not None
            else (os.getenv("SARVAM_WORKSPACE_ID") or getattr(app_config, "SARVAM_WORKSPACE_ID", ""))
        ).strip()
        self.base_url = (
            base_url
            if base_url is not None
            else (
                os.getenv("SARVAM_APPS_BASE_URL")
                or getattr(app_config, "SARVAM_APPS_BASE_URL", "https://apps.sarvam.ai/api")
            )
        ).rstrip("/")
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries

    def _validate_config(self) -> None:
        missing = [
            name
            for name, val in (
                ("SARVAM_API_KEY", self.api_key),
                ("SARVAM_ORG_ID", self.org_id),
                ("SARVAM_WORKSPACE_ID", self.workspace_id),
            )
            if not val
        ]
        if missing:
            raise SarvamConfigError(
                f"Sarvam integration is not configured on the server (missing: {', '.join(missing)})."
            )

    def _headers(self) -> Dict[str, str]:
        return {
            "X-API-Key": self.api_key,
            "Accept": "application/json",
        }

    async def _request_json(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        self._validate_config()
        url = f"{self.base_url}{path}"
        cleaned_params = {k: v for k, v in (params or {}).items() if v is not None}

        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries + 1):
            try:
                async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                    response = await client.request(
                        method=method,
                        url=url,
                        headers=self._headers(),
                        params=cleaned_params or None,
                        json=json_body,
                    )

                if response.status_code in (401, 403):
                    raise SarvamAuthError("Sarvam API rejected the configured credentials.")
                if response.status_code == 404:
                    raise SarvamAPIError("Requested Sarvam resource was not found.", status_code=404)
                if response.status_code == 429:
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise SarvamRateLimitError()
                if response.status_code >= 500:
                    if attempt < self.max_retries:
                        await asyncio.sleep(0.5 * (2**attempt))
                        continue
                    raise SarvamAPIError(
                        f"Sarvam upstream error ({response.status_code}).",
                        status_code=502,
                    )
                if response.status_code >= 400:
                    detail_msg = f"Sarvam request failed with status {response.status_code}."
                    try:
                        err_json = response.json()
                        if isinstance(err_json, dict):
                            raw_detail = err_json.get("detail") or err_json.get("message") or err_json.get("error")
                            if raw_detail:
                                detail_msg = f"Sarvam ({response.status_code}): {str(raw_detail)[:300]}"
                    except Exception:
                        if response.text:
                            detail_msg = f"Sarvam ({response.status_code}): {response.text[:300]}"
                    raise SarvamAPIError(
                        detail_msg,
                        status_code=response.status_code if response.status_code in (400, 409, 422) else 502,
                    )

                if response.status_code == 204 or not response.content:
                    return {"ok": True}
                payload = response.json()
                return payload if isinstance(payload, dict) else {"items": payload}

            except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise SarvamTimeoutError() from exc
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    await asyncio.sleep(0.5 * (2**attempt))
                    continue
                raise SarvamAPIError("Failed to communicate with Sarvam API.", status_code=502) from exc

        raise SarvamAPIError(f"Sarvam request failed: {last_exc}", status_code=502)

    async def _request_bytes(self, path: str) -> Optional[bytes]:
        self._validate_config()
        url = f"{self.base_url}{path}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(url, headers={"X-API-Key": self.api_key})
            if response.status_code == 404:
                return None
            if response.status_code in (401, 403):
                raise SarvamAuthError("Sarvam API rejected the configured credentials.")
            if response.status_code == 429:
                raise SarvamRateLimitError()
            if response.status_code >= 400:
                raise SarvamAPIError(
                    f"Sarvam binary fetch failed with status {response.status_code}.",
                    status_code=502,
                )
            return response.content
        except (httpx.TimeoutException, asyncio.TimeoutError) as exc:
            raise SarvamTimeoutError() from exc
        except httpx.HTTPError as exc:
            raise SarvamAPIError("Failed to fetch binary resource from Sarvam API.", status_code=502) from exc

    @staticmethod
    def _normalize_schedule(raw: Optional[Dict[str, Any]]) -> Optional[SarvamScheduleConfig]:
        if not isinstance(raw, dict):
            return None
        return SarvamScheduleConfig(
            timezone=raw.get("timezone"),
            allowed_start_time=raw.get("allowed_start_time"),
            allowed_end_time=raw.get("allowed_end_time"),
            allowed_days=list(raw.get("allowed_days") or []),
        )

    @classmethod
    def _normalize_campaign_summary(cls, item: Dict[str, Any]) -> OutboundCampaignSummary:
        app_config = item.get("app_config") if isinstance(item.get("app_config"), dict) else {}
        return OutboundCampaignSummary(
            campaign_id=str(item.get("campaign_id") or item.get("id") or ""),
            name=str(item.get("name") or "Untitled Campaign"),
            description=item.get("description"),
            provider="sarvam",
            status=str(item.get("status") or "unknown").lower(),
            app_id=item.get("app_id") or app_config.get("app_id"),
            app_type=item.get("app_type") or app_config.get("app_type"),
            app_version=item.get("app_version") or app_config.get("app_version"),
            start_timestamp=item.get("start_timestamp"),
            end_timestamp=item.get("end_timestamp"),
            created_at=item.get("created_at"),
            updated_at=item.get("updated_at"),
            allowed_schedule=cls._normalize_schedule(item.get("allowed_schedule")),
        )

    @classmethod
    def _normalize_campaign_detail(cls, item: Dict[str, Any]) -> OutboundCampaignDetail:
        base = cls._normalize_campaign_summary(item)
        app_config = item.get("app_config") if isinstance(item.get("app_config"), dict) else {}
        raw_conns = app_config.get("connection_configs") or []
        connections: List[SarvamConnectionSummary] = []
        for conn in raw_conns:
            if not isinstance(conn, dict):
                continue
            nums = [str(p) for p in (conn.get("phone_numbers") or [])]
            connections.append(
                SarvamConnectionSummary(
                    connection_id=conn.get("connection_id"),
                    phone_numbers_count=len(nums),
                    masked_phone_numbers=[mask_phone_number(n) for n in nums],
                    weight=conn.get("weight"),
                )
            )

        webhook_cfg = app_config.get("webhook_config") if isinstance(app_config.get("webhook_config"), dict) else {}
        provider_meta: Dict[str, Any] = {
            "experiment_id": item.get("experiment_id"),
            "created_by": item.get("created_by"),
            "updated_by": item.get("updated_by"),
            "phone_rotation": app_config.get("phone_rotation"),
            "webhook_config": {
                "webhook_id": webhook_cfg.get("webhook_id"),
                "has_url": bool(webhook_cfg.get("url")),
                "metadata": sanitize_provider_payload(webhook_cfg.get("metadata")),
            }
            if webhook_cfg
            else None,
        }

        return OutboundCampaignDetail(
            **base.model_dump(),
            attempts_per_second=app_config.get("attempts_per_second"),
            connection_configs=connections,
            retry_config=sanitize_provider_payload(dict(app_config.get("retry_config") or {})),
            stats=sanitize_provider_payload(dict(item.get("stats") or {})),
            provider_metadata=sanitize_provider_payload(
                {k: v for k, v in provider_meta.items() if v is not None}
            ),
            raw_sarvam_response=sanitize_provider_payload(dict(item)),
            actions_available=list(item.get("actions_available") or []),
        )

    @staticmethod
    def _extract_pagination(
        data: Dict[str, Any],
        raw_items_count: int,
        current_offset: int,
    ) -> Tuple[int, bool, int]:
        """Support both Sarvam top-level pagination (total, next_page_uri) and nested pagination dict."""
        pagination = data.get("pagination")
        if isinstance(pagination, dict):
            total = int(pagination.get("total", current_offset + raw_items_count))
            more = bool(pagination.get("more", False))
            next_offset = pagination.get("next_offset")
            return total, more, int(next_offset) if next_offset is not None else current_offset + raw_items_count

        total = int(data.get("total", current_offset + raw_items_count))
        next_page_uri = data.get("next_page_uri")
        more = bool(next_page_uri) or (current_offset + raw_items_count < total)
        return total, more, current_offset + raw_items_count

    async def list_campaigns(
        self,
        campaign_status: Optional[str] = None,
        search: Optional[str] = None,
        offset: int = 0,
        limit: int = 50,
        sort_by: str = "created_at",
        sort_order: str = "desc",
        fetch_all: bool = False,
    ) -> Tuple[List[OutboundCampaignSummary], int, bool]:
        """List outbound campaigns from Sarvam Scheduling API."""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns"

        if not fetch_all:
            data = await self._request_json(
                "GET",
                path,
                params={
                    "campaign_status": campaign_status,
                    "search": search,
                    "offset": offset,
                    "limit": min(max(limit, 1), 100),
                    "sort_by": sort_by,
                    "sort_order": sort_order,
                },
            )
            raw_items = data.get("items") or []
            total, more, _ = self._extract_pagination(data, len(raw_items), offset)
            return [self._normalize_campaign_summary(i) for i in raw_items], total, more

        all_items: List[OutboundCampaignSummary] = []
        cur_offset = 0
        page_size = 100
        total = 0
        for _ in range(MAX_SARVAM_PAGES):
            data = await self._request_json(
                "GET",
                path,
                params={
                    "campaign_status": campaign_status,
                    "search": search,
                    "offset": cur_offset,
                    "limit": page_size,
                    "sort_by": sort_by,
                    "sort_order": sort_order,
                },
            )
            raw_items = data.get("items") or []
            total, more, next_offset = self._extract_pagination(data, len(raw_items), cur_offset)
            all_items.extend(self._normalize_campaign_summary(i) for i in raw_items)
            if not more or not raw_items or next_offset <= cur_offset:
                break
            cur_offset = next_offset

        return all_items, total, False

    async def get_campaign(self, campaign_id: str) -> OutboundCampaignDetail:
        """Retrieve full details for a single Sarvam outbound campaign."""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns/{campaign_id}"
        data = await self._request_json("GET", path)
        return self._normalize_campaign_detail(data)

    async def list_campaign_cohorts(self, campaign_id: str) -> List[Dict[str, Any]]:
        """Retrieve cohort metadata for a Sarvam outbound campaign."""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns/{campaign_id}/cohorts"
        try:
            data = await self._request_json("GET", path, params={"limit": 50, "offset": 0})
            items = data.get("items") or []
            return [i for i in items if isinstance(i, dict)]
        except SarvamAPIError:
            return []

    async def list_deployments(self) -> List[Dict[str, Any]]:
        """List Sarvam telephony deployments (GET /app-authoring/v1/.../deployments)."""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/deployments"
        all_items: List[Dict[str, Any]] = []
        cur_offset = 0
        try:
            for _ in range(MAX_SARVAM_PAGES):
                data = await self._request_json("GET", path, params={"offset": cur_offset, "limit": 100})
                raw_items = [i for i in (data.get("items") or []) if isinstance(i, dict)]
                all_items.extend(raw_items)
                _, more, next_offset = self._extract_pagination(data, len(raw_items), cur_offset)
                if not more or not raw_items or next_offset <= cur_offset:
                    break
                cur_offset = next_offset
            return all_items
        except SarvamAPIError as exc:
            if exc.status_code == 404:
                return []
            raise

    async def list_agents(
        self,
        offset: int = 0,
        limit: int = 50,
        fetch_all: bool = True,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """List Sarvam voice agents.

        Tries /app-authoring/v1/.../apps first; if Sarvam's public REST API returns 404
        (agent authoring is only exposed via Sarvam MCP OAuth, not X-API-Key REST),
        discovers agents from live deployments and outbound campaigns and explicitly
        marks source='derived_from_campaigns' (incomplete inventory).
        """
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/apps"

        try:
            if not fetch_all:
                data = await self._request_json(
                    "GET",
                    path,
                    params={"offset": offset, "limit": min(max(limit, 1), 100)},
                )
                raw_items = data.get("items") or []
                total, _, _ = self._extract_pagination(data, len(raw_items), offset)
                return raw_items, total

            all_items: List[Dict[str, Any]] = []
            cur_offset = 0
            total = 0
            for _ in range(MAX_SARVAM_PAGES):
                data = await self._request_json(
                    "GET",
                    path,
                    params={"offset": cur_offset, "limit": 100},
                )
                raw_items = data.get("items") or []
                total, more, next_offset = self._extract_pagination(data, len(raw_items), cur_offset)
                all_items.extend(raw_items)
                if not more or not raw_items or next_offset <= cur_offset:
                    break
                cur_offset = next_offset

            return all_items, total
        except SarvamAPIError as exc:
            if exc.status_code != 404:
                raise

        # Partial REST discovery: merge deployments + outbound campaigns (never claim complete)
        deployments = await self.list_deployments()
        campaigns, _, _ = await self.list_campaigns(fetch_all=True)
        by_app_id: Dict[str, Dict[str, Any]] = {}

        for dep in deployments:
            app_id = str(dep.get("app_id") or "").strip()
            if not app_id:
                continue
            by_app_id[app_id] = {
                "app_id": app_id,
                "app_name": dep.get("app_name") or app_id,
                "app_version": dep.get("app_version"),
                "status": dep.get("status"),
                "channel_type": "v2v",
                "is_deployed": True,
                "deployment_associations": [
                    {"deployment_id": dep.get("deployment_id"), "name": dep.get("name"), "status": dep.get("status")}
                ],
                "source": "sarvam_deployments_rest",
            }

        for camp in campaigns:
            if not camp.app_id:
                continue
            existing = by_app_id.get(camp.app_id)
            if existing is None:
                by_app_id[camp.app_id] = {
                    "app_id": camp.app_id,
                    "app_name": camp.app_id,
                    "app_version": camp.app_version,
                    "status": None,
                    "channel_type": "v2v",
                    "is_deployed": None,
                    "versions": None,
                    "deployment_associations": None,
                    "campaign_associations": [
                        {
                            "campaign_id": camp.campaign_id,
                            "name": camp.name,
                            "status": camp.status,
                        }
                    ],
                    "source": "derived_from_campaigns",
                }
            else:
                if (camp.app_version or 0) > (existing.get("app_version") or 0):
                    existing["app_version"] = camp.app_version
                existing.setdefault("campaign_associations", []).append(
                    {
                        "campaign_id": camp.campaign_id,
                        "name": camp.name,
                        "status": camp.status,
                    }
                )

        derived = list(by_app_id.values())
        return derived, len(derived)

    async def get_agent(
        self,
        app_id: str,
        app_version: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Retrieve details for a single Sarvam voice agent (app), or None if not exposed."""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/apps/{app_id}"
        params = {"app_version": app_version} if app_version is not None else None
        try:
            return await self._request_json("GET", path, params=params)
        except SarvamAPIError as exc:
            if exc.status_code == 404:
                return None
            raise

    # ------------------------------------------------------------------
    # Phase 5 REST Operations: Simulated Tests, Phone Tests, Deployments,
    # Campaigns, Cohorts, and Analytics
    # ------------------------------------------------------------------
    async def list_test_suites(self, app_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """GET /evals/v1/{org_id}/{workspace_id}/test-suites"""
        path = f"/evals/v1/{self.org_id}/{self.workspace_id}/test-suites"
        data = await self._request_json("GET", path, params={"app_id": app_id})
        items = data.get("items") or []
        return [sanitize_provider_payload(i) for i in items if isinstance(i, dict)]

    async def run_simulated_eval(
        self,
        test_suite_id: str,
        app_id: str,
        app_version: Optional[int] = None,
    ) -> Dict[str, Any]:
        """POST /evals/v1/{org_id}/{workspace_id}/test-suites/{test_suite_id}/runs"""
        path = f"/evals/v1/{self.org_id}/{self.workspace_id}/test-suites/{test_suite_id}/runs"
        body: Dict[str, Any] = {"app_id": app_id}
        if app_version is not None:
            body["app_version"] = app_version
        data = await self._request_json("POST", path, json_body=body)
        return sanitize_provider_payload(data)

    async def get_eval_run(self, run_id: str) -> Dict[str, Any]:
        """GET /evals/v1/{org_id}/{workspace_id}/runs/{run_id}"""
        path = f"/evals/v1/{self.org_id}/{self.workspace_id}/runs/{run_id}"
        data = await self._request_json("GET", path)
        return sanitize_provider_payload(data)

    async def _resolve_default_connection_config(self) -> Optional[Dict[str, str]]:
        """Best-effort lookup of the workspace's active telephony connection + phone number."""
        try:
            conns_path = f"/telephony/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/connections"
            conns_data = await self._request_json("GET", conns_path, params={"limit": 10})
            items = conns_data.get("items") or []
            for conn in items:
                conn_id = str(conn.get("connection_id") or conn.get("id") or "").strip()
                if not conn_id:
                    continue
                detail = await self._request_json(
                    "GET",
                    f"{conns_path}/{conn_id}",
                    params={"include": "endpoints"},
                )
                endpoints = detail.get("endpoints") or []
                if endpoints and isinstance(endpoints[0], dict) and endpoints[0].get("phone_number"):
                    return {
                        "connection_id": conn_id,
                        "agent_phone_number": str(endpoints[0]["phone_number"]),
                    }
        except Exception as exc:
            logger.debug("Could not auto-resolve Sarvam telephony connection: %s", exc)
        return None

    async def place_phone_test_call(
        self,
        app_id: str,
        phone_numbers: List[str],
        app_version: Optional[int] = None,
        app_variables: Optional[Dict[str, str]] = None,
        connection_config: Optional[Dict[str, str]] = None,
    ) -> Dict[str, Any]:
        """POST /outbounds/v1/orgs/{org_id}/workspaces/{workspace_id}/outbounds"""
        path = f"/outbounds/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/outbounds"
        conn_cfg = connection_config or await self._resolve_default_connection_config()

        app_cfg: Dict[str, Any] = {"app_id": app_id}
        if app_version is not None:
            app_cfg["app_version"] = app_version
        if conn_cfg:
            app_cfg["connection_config"] = conn_cfg

        results: List[Dict[str, Any]] = []
        for phone in phone_numbers:
            user_cfg: Dict[str, Any] = {"user_phone_number": phone}
            if app_variables:
                user_cfg["app_variables"] = app_variables
            body: Dict[str, Any] = {
                "app_config": app_cfg,
                "user_config": user_cfg,
            }
            res = await self._request_json("POST", path, json_body=body)
            results.append(res)

        if len(results) == 1:
            return sanitize_provider_payload(results[0])
        return sanitize_provider_payload({"attempts": results, "count": len(results)})

    async def create_deployment(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        """POST /app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/deployments"""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/deployments"
        data = await self._request_json("POST", path, json_body=payload)
        return sanitize_provider_payload(data)

    async def get_deployment(self, deployment_id: str) -> Dict[str, Any]:
        """GET /app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/deployments/{deployment_id}"""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/deployments/{deployment_id}"
        data = await self._request_json("GET", path)
        return sanitize_provider_payload(data)

    async def update_deployment(self, deployment_id: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """PATCH /app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/deployments/{deployment_id}"""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/deployments/{deployment_id}"
        data = await self._request_json("PATCH", path, json_body=payload)
        return sanitize_provider_payload(data)

    async def update_deployment_status(self, deployment_id: str, status: str) -> Dict[str, Any]:
        """PUT /app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/deployments/{deployment_id}/status"""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/deployments/{deployment_id}/status"
        data = await self._request_json("PUT", path, json_body={"status": status})
        return sanitize_provider_payload(data)

    async def delete_deployment(self, deployment_id: str) -> Dict[str, Any]:
        """DELETE /app-authoring/v1/orgs/{org_id}/workspaces/{workspace_id}/deployments/{deployment_id}"""
        path = f"/app-authoring/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/deployments/{deployment_id}"
        return await self._request_json("DELETE", path)

    async def create_campaign(self, payload: Dict[str, Any]) -> OutboundCampaignDetail:
        """POST /scheduling/v1/orgs/{org_id}/workspaces/{workspace_id}/campaigns"""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns"
        data = await self._request_json("POST", path, json_body=payload)
        return self._normalize_campaign_detail(data)

    async def update_campaign(self, campaign_id: str, payload: Dict[str, Any]) -> OutboundCampaignDetail:
        """PATCH /scheduling/v1/orgs/{org_id}/workspaces/{workspace_id}/campaigns/{campaign_id}"""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns/{campaign_id}"
        data = await self._request_json("PATCH", path, json_body=payload)
        return self._normalize_campaign_detail(data)

    async def update_campaign_status(self, campaign_id: str, status: str) -> Dict[str, Any]:
        """PUT /scheduling/v1/orgs/{org_id}/workspaces/{workspace_id}/campaigns/{campaign_id}/status"""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns/{campaign_id}/status"
        data = await self._request_json("PUT", path, json_body={"status": status})
        return sanitize_provider_payload(data)

    async def stream_cohort_users(
        self,
        campaign_id: str,
        name: str,
        users: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """POST /scheduling/v1/orgs/{org_id}/workspaces/{workspace_id}/campaigns/{campaign_id}/cohorts/stream"""
        path = f"/scheduling/v1/orgs/{self.org_id}/workspaces/{self.workspace_id}/campaigns/{campaign_id}/cohorts/stream"
        data = await self._request_json("POST", path, json_body={"name": name, "users": users})
        return sanitize_provider_payload(data)

    @staticmethod
    def _default_analytics_window(
        start_datetime: Optional[str],
        end_datetime: Optional[str],
    ) -> Tuple[str, str]:
        now = datetime.now(timezone.utc)
        resolved_end = end_datetime or now.isoformat()
        resolved_start = start_datetime or (now - timedelta(days=30)).isoformat()
        return resolved_start, resolved_end

    async def list_interactions(
        self,
        app_id: str,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> Dict[str, Any]:
        """GET /analytics/v1/{org_id}/{workspace_id}/{app_id}/interactions"""
        resolved_start, resolved_end = self._default_analytics_window(start_datetime, end_datetime)
        path = f"/analytics/v1/{self.org_id}/{self.workspace_id}/{app_id}/interactions"
        data = await self._request_json(
            "GET",
            path,
            params={
                "start_datetime": resolved_start,
                "end_datetime": resolved_end,
                "offset": offset,
                "limit": limit,
            },
        )
        return sanitize_provider_payload(data)

    async def list_attempts(
        self,
        app_id: str,
        start_datetime: Optional[str] = None,
        end_datetime: Optional[str] = None,
        offset: int = 0,
        limit: int = 100,
    ) -> Dict[str, Any]:
        """GET /analytics/v1/{org_id}/{workspace_id}/{app_id}/attempts"""
        resolved_start, resolved_end = self._default_analytics_window(start_datetime, end_datetime)
        path = f"/analytics/v1/{self.org_id}/{self.workspace_id}/{app_id}/attempts"
        data = await self._request_json(
            "GET",
            path,
            params={
                "start_datetime": resolved_start,
                "end_datetime": resolved_end,
                "offset": offset,
                "limit": limit,
            },
        )
        return sanitize_provider_payload(data)

    async def get_interaction_transcript(self, app_id: str, interaction_id: str) -> Dict[str, Any]:
        """GET /analytics/v1/{org_id}/{workspace_id}/{app_id}/transcripts/{interaction_id}"""
        encoded_id = quote(interaction_id, safe="")
        path = f"/analytics/v1/{self.org_id}/{self.workspace_id}/{app_id}/transcripts/{encoded_id}"
        data = await self._request_json("GET", path)
        return sanitize_provider_payload(data)

    async def get_interaction_recording(self, app_id: str, interaction_id: str) -> Optional[bytes]:
        """GET /analytics/v1/{org_id}/{workspace_id}/{app_id}/recordings/{interaction_id}"""
        encoded_id = quote(interaction_id, safe="")
        path = f"/analytics/v1/{self.org_id}/{self.workspace_id}/{app_id}/recordings/{encoded_id}"
        return await self._request_bytes(path)
