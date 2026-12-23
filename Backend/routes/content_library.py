from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form, Request
from pydantic import BaseModel
from typing import List, Optional
import re
import uuid
import secrets
from config import FRONTEND_URL
from utils.supabase_client import supabase, get_supabase_admin
from utils.auth import RequestAuth, get_request_auth_required, get_effective_company_id
from utils.redis_client import get_cache, set_cache, delete_cache_pattern
from utils.db.permissions import check_user_permission

router = APIRouter(
    prefix="/api/content-library",
    tags=["Content Library"]
)


# ---------------------------------------------------------------------------
# Function-based folder access
#
# A folder (content_categories row) with NO rows in content_category_functions is
# visible to everyone in the company. With one or more rows it is visible only to
# users whose users.function_id is listed. Management roles (manager and above,
# the same roles the web UI lets create folders) always see every folder.
# ---------------------------------------------------------------------------

class _AccessContext:
    def __init__(self, is_manager: bool, restricted: dict, user_function_id: Optional[str]):
        self.is_manager = is_manager
        self.restricted = restricted  # {category_id(str): set(function_id(str))}
        self.user_function_id = user_function_id

    def can_access(self, category_id) -> bool:
        if self.is_manager:
            return True
        allowed_functions = self.restricted.get(str(category_id))
        if not allowed_functions:  # unrestricted folder
            return True
        return bool(self.user_function_id) and self.user_function_id in allowed_functions


async def _is_content_manager(auth_ctx: RequestAuth) -> bool:
    if not auth_ctx.user_id:
        return False
    return bool(await check_user_permission(auth_ctx.user_id, "manager"))


async def _require_content_manager(auth_ctx: RequestAuth) -> None:
    if not await _is_content_manager(auth_ctx):
        raise HTTPException(
            status_code=403,
            detail="Forbidden: manager, admin or super administrator role is required.",
        )


def _load_restrictions(company_id: str) -> dict:
    res = (
        get_supabase_admin()
        .table("content_category_functions")
        .select("category_id,function_id")
        .eq("company_id", company_id)
        .execute()
    )
    restricted: dict = {}
    for row in (res.data or []):
        restricted.setdefault(str(row["category_id"]), set()).add(str(row["function_id"]))
    return restricted


def _load_user_function_id(user_id: Optional[str], company_id: str) -> Optional[str]:
    if not user_id:
        return None
    res = (
        get_supabase_admin()
        .table("users")
        .select("function_id")
        .eq("user_id", user_id)
        .eq("company_id", company_id)
        .limit(1)
        .execute()
    )
    rows = res.data or []
    fid = rows[0].get("function_id") if rows else None
    return str(fid) if fid else None


async def _get_access_context(auth_ctx: RequestAuth, company_id: str) -> _AccessContext:
    is_manager = await _is_content_manager(auth_ctx)
    if is_manager:
        return _AccessContext(True, _load_restrictions(company_id), None)
    return _AccessContext(
        False,
        _load_restrictions(company_id),
        _load_user_function_id(auth_ctx.user_id, company_id),
    )


def _validate_function_ids(function_ids: List[str], company_id: str) -> List[str]:
    """Return de-duplicated function ids, rejecting any that are not in this company."""
    cleaned = list(dict.fromkeys(str(f).strip() for f in (function_ids or []) if str(f).strip()))
    if not cleaned:
        return []
    res = (
        get_supabase_admin()
        .table("function")
        .select("function_id")
        .eq("company_id", company_id)
        .in_("function_id", cleaned)
        .execute()
    )
    found = {str(r["function_id"]) for r in (res.data or [])}
    invalid = [f for f in cleaned if f not in found]
    if invalid:
        raise HTTPException(status_code=400, detail="One or more functions do not belong to this company")
    return cleaned


def _set_category_functions(category_id: str, function_ids: List[str], company_id: str) -> None:
    """Replace the folder's function assignments. Empty list = visible to everyone."""
    admin_db = get_supabase_admin()
    admin_db.table("content_category_functions").delete().eq("category_id", category_id).eq("company_id", company_id).execute()
    if function_ids:
        admin_db.table("content_category_functions").insert([
            {"category_id": category_id, "function_id": fid, "company_id": company_id}
            for fid in function_ids
        ]).execute()


async def _require_item_access(item_category_id, auth_ctx: RequestAuth, company_id: str) -> None:
    ctx = await _get_access_context(auth_ctx, company_id)
    if not ctx.can_access(item_category_id):
        raise HTTPException(status_code=404, detail="Content item not found")


# Likes are switched off. The endpoint, the content_library_likes table and its data are
# kept on purpose; flip this to True to bring the feature back.
LIKES_ENABLED = False


# ---------------------------------------------------------------------------
# Share links
#
# A link (file / bundle of files / whole folder) never expires. Opening it needs a
# logged-in user; access is re-checked on every open: same company AND the folder's
# function access rule. No request-access flow: blocked users just get a message.
# ---------------------------------------------------------------------------

_MAX_BUNDLE_ITEMS = 200


def _share_counts_rows(company_id: str, column_filter) -> list:
    res = column_filter(
        get_supabase_admin()
        .table("content_library_share_links")
        .select("link_type,category_id,item_ids")
        .eq("company_id", company_id)
    ).execute()
    return res.data or []


def _item_share_counts(item_ids: List[str], company_id: str) -> dict:
    """{item_id: number of share links (file or bundle) that include it}"""
    if not item_ids:
        return {}
    try:
        rows = _share_counts_rows(company_id, lambda q: q.overlaps("item_ids", item_ids))
    except Exception as e:
        print(f"[content_library] Share count enrichment skipped: {e}")
        return {}
    wanted = set(item_ids)
    counts: dict = {}
    for row in rows:
        for iid in (row.get("item_ids") or []):
            if str(iid) in wanted:
                counts[str(iid)] = counts.get(str(iid), 0) + 1
    return counts


def _folder_share_counts(company_id: str) -> dict:
    """{category_id: number of folder share links}"""
    try:
        rows = _share_counts_rows(company_id, lambda q: q.eq("link_type", "folder"))
    except Exception as e:
        print(f"[content_library] Folder share count enrichment skipped: {e}")
        return {}
    counts: dict = {}
    for row in rows:
        cid = str(row.get("category_id"))
        counts[cid] = counts.get(cid, 0) + 1
    return counts


_LOCAL_ORIGIN_RE = re.compile(r"^http://(localhost|127\.0\.0\.1)(:\d{1,5})?$")


def _local_dev_origin(request: Optional[Request]) -> Optional[str]:
    """Origin of a local web dev server making this call (http://localhost:3000, ...), else None.
    Lets links created while developing point at the dev server instead of a production host that
    may not have the share page yet. Never applies to real tenant hosts."""
    if request is None:
        return None
    origin = (request.headers.get("origin") or "").strip().rstrip("/").lower()
    return origin if _LOCAL_ORIGIN_RE.match(origin) else None


def _share_base_url(company_id: str) -> str:
    """Tenant host for this company (custom domain, else <subdomain>.workfloww.ai), else FRONTEND_URL.
    Tolerates environments where companies.subdomain does not exist yet."""
    admin_db = get_supabase_admin()
    row = None
    for cols in ("domain,subdomain", "domain"):
        try:
            res = admin_db.table("companies").select(cols).eq("company_id", company_id).limit(1).execute()
            row = (res.data or [None])[0]
            break
        except Exception:
            continue
    row = row or {}
    domain = (row.get("domain") or "").strip().lower()
    subdomain = (row.get("subdomain") or "").strip().lower()
    host_re = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")
    if domain:
        domain = re.sub(r"^https?://", "", domain).strip("/")
        if host_re.match(domain):
            return f"https://{domain}"
    if subdomain and re.match(r"^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", subdomain):
        return f"https://{subdomain}.workfloww.ai"
    return (FRONTEND_URL or "").rstrip("/")


class CreateShareLinkRequest(BaseModel):
    item_ids: Optional[List[str]] = None
    category_id: Optional[str] = None


@router.post("/share-links")
async def create_share_link(
    payload: CreateShareLinkRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id),
    request: Request = None,
):
    """
    Create (or reuse) a never-expiring share link for one file, several files, or a folder.
    Anyone who can see every target can create it.
    """
    if not auth_ctx.user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    item_ids = list(dict.fromkeys(str(i).strip() for i in (payload.item_ids or []) if str(i).strip()))
    category_id = (payload.category_id or "").strip() or None
    if bool(item_ids) == bool(category_id):
        raise HTTPException(status_code=400, detail="Provide either item_ids or category_id")
    if len(item_ids) > _MAX_BUNDLE_ITEMS:
        raise HTTPException(status_code=400, detail=f"Too many files in one link (max {_MAX_BUNDLE_ITEMS})")

    try:
        ctx = await _get_access_context(auth_ctx, effective_company_id)
        admin_db = get_supabase_admin()

        if category_id:
            cat = (
                admin_db.table("content_categories").select("id")
                .eq("id", category_id).eq("company_id", effective_company_id).limit(1).execute()
            )
            if not cat.data or not ctx.can_access(category_id):
                raise HTTPException(status_code=404, detail="Folder not found")
            link_type, target_key = "folder", f"folder:{category_id}"
        else:
            rows = (
                admin_db.table("content_library_items").select("id,category_id")
                .eq("company_id", effective_company_id).in_("id", item_ids).execute()
            ).data or []
            found = {str(r["id"]): r for r in rows}
            if len(found) != len(item_ids) or not all(ctx.can_access(r.get("category_id")) for r in found.values()):
                raise HTTPException(status_code=404, detail="Content item not found")
            item_ids = sorted(item_ids)
            link_type = "file" if len(item_ids) == 1 else "bundle"
            target_key = f"{link_type}:{','.join(item_ids)}"

        existing = (
            admin_db.table("content_library_share_links").select("token,link_type")
            .eq("created_by", auth_ctx.user_id).eq("target_key", target_key).limit(1).execute()
        ).data
        if existing:
            token, link_type = existing[0]["token"], existing[0]["link_type"]
        else:
            token = secrets.token_urlsafe(32)
            admin_db.table("content_library_share_links").insert({
                "token": token,
                "company_id": effective_company_id,
                "link_type": link_type,
                "category_id": category_id,
                "item_ids": item_ids or None,
                "target_key": target_key,
                "created_by": auth_ctx.user_id,
            }).execute()
            delete_cache_pattern(f"content_library:{effective_company_id}:*")

        url = f"{_local_dev_origin(request) or _share_base_url(effective_company_id)}/content-library/share/{token}"
        return {"success": True, "data": {"token": token, "url": url, "link_type": link_type}}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create share link: {str(e)}")


_ITEM_COLUMNS = "id,title,description,category_id,file_url,file_type,file_size,uploaded_by,created_at,updated_at"


@router.get("/share-links/{token}")
async def resolve_share_link(
    token: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Open a share link. Requires login. Blocked (403, no metadata, no request-access flow) when
    the link belongs to another company or the caller's function can't access the folder.
    """
    if not token or len(token) > 128:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "This link was not found."})

    try:
        admin_db = get_supabase_admin()
        link_rows = (
            admin_db.table("content_library_share_links")
            .select("company_id,link_type,category_id,item_ids")
            .eq("token", token).limit(1).execute()
        ).data
        if not link_rows:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "This link was not found."})
        link = link_rows[0]

        if str(link["company_id"]) != str(effective_company_id):
            raise HTTPException(status_code=403, detail={
                "code": "cross_company",
                "message": "This link belongs to another organization and can't be opened with your account.",
            })

        ctx = await _get_access_context(auth_ctx, effective_company_id)
        denied = HTTPException(status_code=403, detail={
            "code": "no_function_access",
            "message": "Your function doesn't have access to this content. Contact your manager if you need it.",
        })

        if link["link_type"] == "folder":
            cat_rows = (
                admin_db.table("content_categories").select("id,name")
                .eq("id", link["category_id"]).eq("company_id", effective_company_id).limit(1).execute()
            ).data
            if not cat_rows:
                raise HTTPException(status_code=404, detail={"code": "not_found", "message": "This link was not found."})
            if not ctx.can_access(link["category_id"]):
                raise denied
            items = (
                admin_db.table("content_library_items").select(_ITEM_COLUMNS)
                .eq("company_id", effective_company_id).eq("category_id", link["category_id"])
                .order("created_at", desc=True).execute()
            ).data or []
            return {"success": True, "data": {
                "link_type": "folder", "title": cat_rows[0]["name"],
                "category": cat_rows[0], "items": items, "hidden_count": 0,
            }}

        wanted = [str(i) for i in (link.get("item_ids") or [])]
        rows = (
            admin_db.table("content_library_items").select(_ITEM_COLUMNS)
            .eq("company_id", effective_company_id).in_("id", wanted).execute()
        ).data or []
        if not rows:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "This link was not found."})
        visible = [r for r in rows if ctx.can_access(r.get("category_id"))]
        if not visible:
            raise denied
        visible.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        title = (visible[0].get("title") or "Shared file") if link["link_type"] == "file" else f"{len(visible)} shared files"
        return {"success": True, "data": {
            "link_type": link["link_type"], "title": title, "category": None,
            "items": visible, "hidden_count": len(rows) - len(visible),
        }}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to open share link: {str(e)}")


def _safe_storage_file_name(filename: str) -> str:
    raw_name = (filename or "upload").strip()
    if not raw_name:
        return "upload"

    name_part, ext_part = raw_name.rsplit(".", 1) if "." in raw_name else (raw_name, "")
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", name_part).strip("._-") or "upload"
    safe_ext = re.sub(r"[^A-Za-z0-9]+", "", ext_part).strip("._-")
    return f"{safe_name}.{safe_ext}" if safe_ext else safe_name


@router.get("/categories")
async def get_categories(
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Get predefined categories for the company.
    """
    try:
        ctx = await _get_access_context(auth_ctx, effective_company_id)

        # The response depends on who is asking: managers see everything (plus the
        # function assignments), others only what their function may access.
        audience = "mgr" if ctx.is_manager else f"fn:{ctx.user_function_id or 'none'}"
        cache_key = f"content_library:{effective_company_id}:categories:{audience}"
        cached = get_cache(cache_key)
        if cached:
            return cached

        result = (
            supabase
            .table("content_categories")
            .select("id,company_id,name,created_at,updated_at")
            .eq("company_id", effective_company_id)
            .order("name", desc=False)
            .execute()
        )
        folder_share_counts = _folder_share_counts(effective_company_id) if ctx.is_manager else {}
        categories = []
        for cat in (result.data or []):
            if not ctx.can_access(cat["id"]):
                continue
            function_ids = sorted(ctx.restricted.get(str(cat["id"]), set()))
            cat["restricted"] = bool(function_ids)
            if ctx.is_manager:
                cat["function_ids"] = function_ids
                cat["share_count"] = folder_share_counts.get(str(cat["id"]), 0)
            categories.append(cat)

        response_payload = {"success": True, "data": categories}
        set_cache(cache_key, response_payload, ttl=300)
        return response_payload
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class CreateCategoryRequest(BaseModel):
    name: str
    function_ids: Optional[List[str]] = None


class CategoryAccessRequest(BaseModel):
    function_ids: List[str] = []


@router.get("/categories/{category_id}/access")
async def get_category_access(
    category_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Which functions can access this folder. Empty list = everyone in the company.
    """
    await _require_content_manager(auth_ctx)
    try:
        cat_res = (
            supabase.table("content_categories").select("id")
            .eq("id", category_id).eq("company_id", effective_company_id).execute()
        )
        if not cat_res.data:
            raise HTTPException(status_code=404, detail="Folder not found")
        restricted = _load_restrictions(effective_company_id)
        function_ids = sorted(restricted.get(str(category_id), set()))
        return {"success": True, "data": {"category_id": category_id, "function_ids": function_ids, "restricted": bool(function_ids)}}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/categories/{category_id}/access")
async def set_category_access(
    category_id: str,
    payload: CategoryAccessRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Set which functions can access this folder. Empty list = everyone in the company.
    """
    await _require_content_manager(auth_ctx)
    try:
        cat_res = (
            supabase.table("content_categories").select("id")
            .eq("id", category_id).eq("company_id", effective_company_id).execute()
        )
        if not cat_res.data:
            raise HTTPException(status_code=404, detail="Folder not found")

        function_ids = _validate_function_ids(payload.function_ids, effective_company_id)
        _set_category_functions(category_id, function_ids, effective_company_id)
        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "data": {"category_id": category_id, "function_ids": function_ids, "restricted": bool(function_ids)}}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/categories")
async def create_category(
    payload: CreateCategoryRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Create a new folder/category in the company's Content Library.
    """
    await _require_content_manager(auth_ctx)
    clean_name = (payload.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Folder name is required")

    try:
        function_ids = _validate_function_ids(payload.function_ids or [], effective_company_id)

        existing = (
            supabase
            .table("content_categories")
            .select("id,name")
            .eq("company_id", effective_company_id)
            .ilike("name", clean_name)
            .execute()
        )
        if existing.data:
            raise HTTPException(status_code=409, detail="A folder with this name already exists")

        inserted = (
            supabase
            .table("content_categories")
            .insert({"company_id": effective_company_id, "name": clean_name})
            .execute()
        )
        created = inserted.data[0] if inserted.data else None
        if created and function_ids:
            _set_category_functions(created["id"], function_ids, effective_company_id)
            created["restricted"] = True
            created["function_ids"] = function_ids
        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "data": created}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/categories/{category_id}")
async def delete_category(
    category_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Delete a folder/category and all content items inside it.
    """
    await _require_content_manager(auth_ctx)
    try:
        cat_res = (
            supabase
            .table("content_categories")
            .select("id")
            .eq("id", category_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        if not cat_res.data:
            raise HTTPException(status_code=404, detail="Folder not found")

        items_res = (
            supabase
            .table("content_library_items")
            .select("id,file_url")
            .eq("category_id", category_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        items_to_delete = items_res.data or []

        if items_to_delete:
            import urllib.parse
            admin_storage = get_supabase_admin().storage
            bucket_name = "content library"
            storage_paths = []
            for item in items_to_delete:
                file_url = item.get("file_url") or ""
                unquoted_url = urllib.parse.unquote(file_url)
                if f"/public/{bucket_name}/" in unquoted_url:
                    storage_paths.append(unquoted_url.split(f"/public/{bucket_name}/")[-1])
            if storage_paths:
                admin_storage.from_(bucket_name).remove(storage_paths)

            supabase.table("content_library_items").delete().eq("category_id", category_id).eq("company_id", effective_company_id).execute()

        supabase.table("content_categories").delete().eq("id", category_id).eq("company_id", effective_company_id).execute()
        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "deleted_items": len(items_to_delete)}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/items")
async def get_content_items(
    category_id: Optional[str] = None,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Get uploaded content items for the company, optionally filtered by category.
    Managers and above also get share_count (number of share links including the item).
    """
    try:
        ctx = await _get_access_context(auth_ctx, effective_company_id)
        if category_id and not ctx.can_access(category_id):
            raise HTTPException(status_code=404, detail="Folder not found")

        # Per-user (liked_by_me) AND per-audience, so a function change never
        # serves a stale, previously-allowed response.
        audience = "mgr" if ctx.is_manager else f"fn:{ctx.user_function_id or 'none'}"
        cache_key = f"content_library:{effective_company_id}:items:{category_id or 'all'}:{auth_ctx.user_id}:{audience}"
        cached = get_cache(cache_key)
        if cached:
            return cached

        query = supabase.table("content_library_items").select("id,title,description,category_id,file_url,file_type,file_size,uploaded_by,created_at,updated_at").eq("company_id", effective_company_id)
        if category_id:
            query = query.eq("category_id", category_id)

        result = query.order("created_at", desc=True).execute()
        items = [i for i in (result.data or []) if ctx.can_access(i.get("category_id"))]

        if items and LIKES_ENABLED:
            item_ids = [str(item["id"]) for item in items if item.get("id")]
            like_counts = {}
            liked_by_me_set = set()
            try:
                likes_res = (
                    get_supabase_admin().table("content_library_likes")
                    .select("item_id,user_id")
                    .eq("company_id", effective_company_id)
                    .in_("item_id", item_ids)
                    .execute()
                )
                for row in (likes_res.data or []):
                    iid = str(row.get("item_id"))
                    like_counts[iid] = like_counts.get(iid, 0) + 1
                    if str(row.get("user_id")) == str(auth_ctx.user_id):
                        liked_by_me_set.add(iid)
            except Exception as like_err:
                print(f"[content_library] Likes enrichment skipped: {like_err}")
            for item in items:
                iid = str(item["id"])
                item["like_count"] = like_counts.get(iid, 0)
                item["liked_by_me"] = iid in liked_by_me_set

        # Share counts are manager-and-above only; plain users never receive them.
        if items and ctx.is_manager:
            share_counts = _item_share_counts(
                [str(i["id"]) for i in items if i.get("id")], effective_company_id
            )
            for item in items:
                item["share_count"] = share_counts.get(str(item["id"]), 0)

        response_payload = {"success": True, "data": items}
        set_cache(cache_key, response_payload, ttl=300)
        return response_payload
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/upload")
async def upload_content(
    category_id: str = Form(...),
    title: str = Form(...),
    description: Optional[str] = Form(""),
    file: UploadFile = File(...),
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Upload a file to the content library bucket and save the record in DB.
    """
    await _require_content_manager(auth_ctx)
    try:
        # Validate category belongs to company (using RLS context-aware supabase proxy)
        cat_result = supabase.table("content_categories").select("id").eq("id", category_id).eq("company_id", effective_company_id).execute()
        if not cat_result.data:
            raise HTTPException(status_code=400, detail="Invalid category ID")

        # Read file bytes
        file_bytes = await file.read()
        
        # Unique file path to avoid collisions ({effective_company_id}/uploads/...)
        file_name = getattr(file, "filename", None) or "upload"
        file_name_clean = _safe_storage_file_name(file_name)
        storage_path = f"{effective_company_id}/uploads/{uuid.uuid4()}_{file_name_clean}"
        
        # Upload to Supabase Storage Bucket using service client to avoid Storage API 403
        admin_storage = get_supabase_admin().storage
        bucket_name = "content library"
        content_type = getattr(file, "content_type", None) or "application/octet-stream"
        
        upload_res = admin_storage.from_(bucket_name).upload(
            path=storage_path,
            file=file_bytes,
            file_options={"content-type": content_type}
        )
        
        # Get public URL
        public_url = admin_storage.from_(bucket_name).get_public_url(storage_path)

        # Resolve user ID for attribution
        auth_user_id = auth_ctx.user_id
        if auth_ctx.claims:
            claim_id = auth_ctx.claims.get("sub") or auth_ctx.claims.get("uid")
            if claim_id:
                try:
                    uuid.UUID(str(claim_id))
                    auth_user_id = claim_id
                except ValueError:
                    pass
        
        # Save to database using context-aware supabase proxy (RLS enforced)
        db_insert = supabase.table("content_library_items").insert({
            "category_id": category_id,
            "company_id": effective_company_id,
            "title": title,
            "description": description,
            "file_url": public_url,
            "file_type": content_type,
            "file_size": len(file_bytes),
            "uploaded_by": auth_user_id
        }).execute()

        if not db_insert.data:
            raise Exception("Failed to insert record into content_library_items")

        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "data": db_insert.data[0]}

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Failed to upload content: {str(e)}")


@router.delete("/items/{item_id}")
async def delete_content(
    item_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Delete a content item and its file from storage.
    """
    await _require_content_manager(auth_ctx)
    try:
        # Get the item (using RLS context-aware supabase proxy)
        item_res = supabase.table("content_library_items").select("id,title,description,category_id,file_url,file_type,file_size,uploaded_by,created_at,updated_at").eq("id", item_id).eq("company_id", effective_company_id).execute()
        if not item_res.data:
            raise HTTPException(status_code=404, detail="Content item not found")
        
        item = item_res.data[0]
        
        # Delete from DB
        supabase.table("content_library_items").delete().eq("id", item_id).execute()
        
        # Delete from storage using admin client
        import urllib.parse
        admin_storage = get_supabase_admin().storage
        bucket_name = "content library"
        unquoted_url = urllib.parse.unquote(item["file_url"])
        if f"/public/{bucket_name}/" in unquoted_url:
            path = unquoted_url.split(f"/public/{bucket_name}/")[-1]
            admin_storage.from_(bucket_name).remove([path])
            
        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "message": "Content deleted successfully"}
        
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class MoveContentRequest(BaseModel):
    category_id: str


@router.patch("/items/{item_id}")
async def move_content_item(
    item_id: str,
    payload: MoveContentRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Move a content item to a different folder/category.
    """
    await _require_content_manager(auth_ctx)
    try:
        item_res = (
            supabase
            .table("content_library_items")
            .select("id")
            .eq("id", item_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        if not item_res.data:
            raise HTTPException(status_code=404, detail="Content item not found")

        cat_res = (
            supabase
            .table("content_categories")
            .select("id")
            .eq("id", payload.category_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        if not cat_res.data:
            raise HTTPException(status_code=404, detail="Target folder not found")

        updated = (
            supabase
            .table("content_library_items")
            .update({"category_id": payload.category_id})
            .eq("id", item_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "data": updated.data[0] if updated.data else None}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class ShareContentRequest(BaseModel):
    share_channel: str = "copy_link"
    shared_with_user_id: Optional[str] = None
    note: Optional[str] = None


@router.post("/items/{item_id}/like")
async def toggle_content_like(
    item_id: str,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Toggle like/unlike on a content library item for the authenticated user.
    DISABLED: likes are switched off (LIKES_ENABLED). Code and data are kept so the
    feature can be turned back on.
    """
    if not LIKES_ENABLED:
        raise HTTPException(status_code=410, detail="Likes are disabled")
    if not auth_ctx.user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        admin_db = get_supabase_admin()
        item_res = (
            admin_db.table("content_library_items")
            .select("id,category_id")
            .eq("id", item_id)
            .eq("company_id", effective_company_id)
            .limit(1)
            .execute()
        )
        if not item_res.data:
            raise HTTPException(status_code=404, detail="Content item not found")
        await _require_item_access(item_res.data[0].get("category_id"), auth_ctx, effective_company_id)

        existing = (
            admin_db.table("content_library_likes")
            .select("id")
            .eq("item_id", item_id)
            .eq("user_id", auth_ctx.user_id)
            .limit(1)
            .execute()
        )

        if existing.data:
            admin_db.table("content_library_likes").delete().eq("id", existing.data[0]["id"]).execute()
            liked = False
        else:
            admin_db.table("content_library_likes").insert({
                "item_id": item_id,
                "user_id": auth_ctx.user_id,
                "company_id": effective_company_id
            }).execute()
            liked = True

        count_res = (
            admin_db.table("content_library_likes")
            .select("id", count="exact")
            .eq("item_id", item_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        like_count = count_res.count if count_res.count is not None else len(count_res.data or [])

        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "liked": liked, "like_count": like_count}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to toggle like: {str(e)}")


@router.post("/items/{item_id}/share")
async def share_content_item(
    item_id: str,
    payload: ShareContentRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Record a share event for a content library item.
    """
    if not auth_ctx.user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        admin_db = get_supabase_admin()
        item_res = (
            admin_db.table("content_library_items")
            .select("id,category_id")
            .eq("id", item_id)
            .eq("company_id", effective_company_id)
            .limit(1)
            .execute()
        )
        if not item_res.data:
            raise HTTPException(status_code=404, detail="Content item not found")
        await _require_item_access(item_res.data[0].get("category_id"), auth_ctx, effective_company_id)

        admin_db.table("content_library_shares").insert({
            "item_id": item_id,
            "shared_by": auth_ctx.user_id,
            "shared_with_user_id": payload.shared_with_user_id or None,
            "share_channel": (payload.share_channel or "copy_link").strip().lower(),
            "note": (payload.note or "").strip() or None,
            "company_id": effective_company_id
        }).execute()

        count_res = (
            admin_db.table("content_library_shares")
            .select("id", count="exact")
            .eq("item_id", item_id)
            .eq("company_id", effective_company_id)
            .execute()
        )
        share_count = count_res.count if count_res.count is not None else len(count_res.data or [])

        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        return {"success": True, "share_count": share_count}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to record share: {str(e)}")
