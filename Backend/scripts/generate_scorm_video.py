"""Generate one SCORM package for an existing processed module.

Usage:
    python Backend/scripts/generate_scorm_video.py <processed_module_id>
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from dotenv import load_dotenv

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Standalone CLI execution does not go through the backend process, so load
# Backend/.env explicitly instead of depending on the current working folder.
load_dotenv(os.path.join(BACKEND_DIR, ".env"))

from interactive_video.scorm.pipeline import run_scorm_pipeline
from utils.supabase_client import supabase_admin


async def main(processed_module_id: str, segment_limit: int | None = None) -> int:
    try:
        module = (
            supabase_admin.table("processed_modules")
            .select("processed_module_id, original_module_id")
            .eq("processed_module_id", processed_module_id)
            .maybe_single()
            .execute()
        )
    except Exception as exc:
        message = str(exc)
        if "scorm_video" in message.lower():
            print("SCORM tables are not available. Apply Backend/migrations/20261221_create_scorm_video_tables.sql first.", file=sys.stderr)
        else:
            print(f"Supabase lookup failed: {message}", file=sys.stderr)
        return 1
    if not module.data:
        print(f"Processed module not found: {processed_module_id}", file=sys.stderr)
        return 1

    training = (
        supabase_admin.table("training_modules")
        .select("company_id")
        .eq("module_id", module.data["original_module_id"])
        .maybe_single()
        .execute()
    )
    company_id = training.data.get("company_id") if training.data else None
    company = (
        supabase_admin.table("companies")
        .select("subscription_addons")
        .eq("company_id", company_id)
        .maybe_single()
        .execute()
        if company_id else None
    )
    addons = company.data.get("subscription_addons", []) if company and company.data else []
    if "lucid_studio_video_scorm" not in addons:
        print("SCORM is not enabled for this module's company.", file=sys.stderr)
        return 1

    try:
        job = supabase_admin.table("scorm_video_jobs").insert({
            "processed_module_id": processed_module_id,
            "status": "pending",
            "avatar_mode": "simli_avatar",
        }).execute()
    except Exception as exc:
        print(f"Could not insert scorm_video_jobs row: {exc}", file=sys.stderr)
        print("Confirm that Backend/migrations/20261221_create_scorm_video_tables.sql has been applied to the active Supabase project.", file=sys.stderr)
        return 1
    if not job.data:
        print("Could not create SCORM job.", file=sys.stderr)
        return 1

    job_id = job.data[0]["id"]
    print(f"Starting SCORM job {job_id} for {processed_module_id}")
    success = await run_scorm_pipeline(job_id, processed_module_id, "simli_avatar", segment_limit)
    return 0 if success else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate a SCORM package for one processed module")
    parser.add_argument("processed_module_id")
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Development mode: render only the first N segments (for example --limit 1)",
    )
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(main(args.processed_module_id, args.limit)))
    except Exception as exc:
        print(f"SCORM CLI failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
