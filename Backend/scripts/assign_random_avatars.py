"""Give EVERY existing user a random preset avatar (overwrites any current avatar_url).

Usage (from Backend/):
    python scripts/assign_random_avatars.py --dry-run             # show what would change, write nothing
    python scripts/assign_random_avatars.py --dry-run --company-id <uuid>
    python scripts/assign_random_avatars.py                       # asks for confirmation, then writes
    python scripts/assign_random_avatars.py --yes                 # no prompt (CI / scripted use)

Avatars come from data/avatar_manifest.json (run `npm run avatars:build` in Frontend/ after
adding SVGs). Updates are grouped per avatar so it needs one query per avatar per chunk,
not one per user. It targets whatever Supabase project your Backend .env points to.
"""
import argparse
import random
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional

# Allow direct execution: python scripts/assign_random_avatars.py
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from utils.auth_bridge import get_service_supabase_client  # noqa: E402
from utils.avatars import available_avatar_urls  # noqa: E402

PAGE_SIZE = 1000
UPDATE_CHUNK = 200


def fetch_users(db, company_id: Optional[str]) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    offset = 0
    while True:
        query = db.table("users").select("user_id,company_id,avatar_url").order("user_id")
        if company_id:
            query = query.eq("company_id", company_id)
        batch = query.range(offset, offset + PAGE_SIZE - 1).execute().data or []
        rows.extend(batch)
        if len(batch) < PAGE_SIZE:
            return rows
        offset += PAGE_SIZE


def main() -> int:
    parser = argparse.ArgumentParser(description="Assign a random preset avatar to every user.")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan without writing anything")
    parser.add_argument("--company-id", help="Only update users of this company")
    parser.add_argument("--yes", action="store_true", help="Skip the confirmation prompt")
    parser.add_argument("--seed", type=int, help="Seed the random choice (repeatable runs)")
    args = parser.parse_args()

    avatars = available_avatar_urls()
    if not avatars:
        print("No avatars in data/avatar_manifest.json. Add mc-<n>.svg files and run `npm run avatars:build` in Frontend/.")
        return 1
    if args.seed is not None:
        random.seed(args.seed)

    db = get_service_supabase_client()
    users = fetch_users(db, args.company_id)
    if not users:
        print("No users found.")
        return 0

    plan: Dict[str, List[str]] = defaultdict(list)
    for u in users:
        plan[random.choice(avatars)].append(u["user_id"])

    scope = f"company {args.company_id}" if args.company_id else "ALL companies"
    already = sum(1 for u in users if u.get("avatar_url"))
    print(f"Users to update: {len(users)} ({scope}); {already} currently have an avatar and will be overwritten.")
    for url, count in sorted(Counter({k: len(v) for k, v in plan.items()}).items()):
        print(f"  {url}: {count}")

    if args.dry_run:
        print("Dry run: nothing was written.")
        return 0

    if not args.yes and input("Type 'yes' to write these changes: ").strip().lower() != "yes":
        print("Aborted.")
        return 1

    done = 0
    for url, ids in plan.items():
        for i in range(0, len(ids), UPDATE_CHUNK):
            chunk = ids[i : i + UPDATE_CHUNK]
            db.table("users").update({"avatar_url": url}).in_("user_id", chunk).execute()
            done += len(chunk)
        print(f"  updated {done}/{len(users)}")

    # Best effort: drop cached employee lists so admin screens pick the change up.
    try:
        from utils.redis_client import invalidate_employees_bootstrap_cache

        for company in {u["company_id"] for u in users if u.get("company_id")}:
            invalidate_employees_bootstrap_cache(company)
    except Exception as exc:  # cache is optional
        print(f"Cache invalidation skipped: {exc}")

    print(f"Done. {done} user(s) updated. Open sessions refresh their profile within ~30s or on next login.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
