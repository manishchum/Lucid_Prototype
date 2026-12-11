from fastapi import APIRouter, HTTPException, Depends, UploadFile, File, Form
from pydantic import BaseModel
from typing import List, Optional
import re
import uuid
from utils.supabase_client import supabase, get_supabase_admin
from utils.auth import RequestAuth, get_request_auth_required, get_effective_company_id
from utils.redis_client import get_cache, set_cache, delete_cache_pattern

router = APIRouter(
    prefix="/api/content-library",
    tags=["Content Library"]
)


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
    cache_key = f"content_library:{effective_company_id}:categories"
    cached = get_cache(cache_key)
    if cached:
        return cached

    try:
        result = (
            supabase
            .table("content_categories")
            .select("id,company_id,name,created_at,updated_at")
            .eq("company_id", effective_company_id)
            .order("name", desc=False)
            .execute()
        )
        response_payload = {"success": True, "data": result.data or []}
        set_cache(cache_key, response_payload, ttl=300)
        return response_payload
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class CreateCategoryRequest(BaseModel):
    name: str


@router.post("/categories")
async def create_category(
    payload: CreateCategoryRequest,
    auth_ctx: RequestAuth = Depends(get_request_auth_required),
    effective_company_id: str = Depends(get_effective_company_id)
):
    """
    Create a new folder/category in the company's Content Library.
    """
    clean_name = (payload.name or "").strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="Folder name is required")

    try:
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
        delete_cache_pattern(f"content_library:{effective_company_id}:*")
        created = inserted.data[0] if inserted.data else None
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
    Get uploaded content items for the company, optionally filtered by category,
    enriched with like_count, liked_by_me, and share_count.
    """
    cache_key = f"content_library:{effective_company_id}:items:{category_id or 'all'}:{auth_ctx.user_id}"
    cached = get_cache(cache_key)
    if cached:
        return cached

    try:
        query = supabase.table("content_library_items").select("id,title,description,category_id,file_url,file_type,file_size,uploaded_by,created_at,updated_at").eq("company_id", effective_company_id)
        if category_id:
            query = query.eq("category_id", category_id)
            
        result = query.order("created_at", desc=True).execute()
        items = result.data or []

        if items:
            item_ids = [str(item["id"]) for item in items if item.get("id")]
            like_counts = {}
            liked_by_me_set = set()
            share_counts = {}

            try:
                admin_db = get_supabase_admin()
                likes_res = (
                    admin_db.table("content_library_likes")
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

            try:
                admin_db = get_supabase_admin()
                shares_res = (
                    admin_db.table("content_library_shares")
                    .select("item_id")
                    .eq("company_id", effective_company_id)
                    .in_("item_id", item_ids)
                    .execute()
                )
                for row in (shares_res.data or []):
                    iid = str(row.get("item_id"))
                    share_counts[iid] = share_counts.get(iid, 0) + 1
            except Exception as share_err:
                print(f"[content_library] Shares enrichment skipped: {share_err}")

            for item in items:
                iid = str(item["id"])
                item["like_count"] = like_counts.get(iid, 0)
                item["liked_by_me"] = iid in liked_by_me_set
                item["share_count"] = share_counts.get(iid, 0)

        response_payload = {"success": True, "data": items}
        set_cache(cache_key, response_payload, ttl=300)
        return response_payload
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
    """
    if not auth_ctx.user_id:
        raise HTTPException(status_code=401, detail="Unauthorized")

    try:
        admin_db = get_supabase_admin()
        item_res = (
            admin_db.table("content_library_items")
            .select("id")
            .eq("id", item_id)
            .eq("company_id", effective_company_id)
            .limit(1)
            .execute()
        )
        if not item_res.data:
            raise HTTPException(status_code=404, detail="Content item not found")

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
            .select("id")
            .eq("id", item_id)
            .eq("company_id", effective_company_id)
            .limit(1)
            .execute()
        )
        if not item_res.data:
            raise HTTPException(status_code=404, detail="Content item not found")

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
