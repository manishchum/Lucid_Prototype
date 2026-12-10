import atexit
import json
import os

import redis

redis_ssl = os.getenv("REDIS_SSL", "false").lower() in ("true", "1", "yes")

from dotenv import load_dotenv
load_dotenv()
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))

redis_client = redis.Redis(
    host=os.getenv("REDIS_HOST", "127.0.0.1"),
    port=int(os.getenv("REDIS_PORT") or 6379),
    username=os.getenv("REDIS_USERNAME"),
    password=os.getenv("REDIS_PASSWORD"),
    decode_responses=True,
    ssl=redis_ssl,
    max_connections=int(os.getenv("REDIS_MAX_CONNECTIONS", "50")),
    socket_timeout=5.0,
    socket_connect_timeout=3.0,
    socket_keepalive=True,
    retry_on_timeout=True,
    health_check_interval=30,
)

def close_redis_client() -> None:
    """Gracefully disconnects idle/pooled Redis sockets on shutdown/reload."""
    try:
        redis_client.connection_pool.disconnect(inuse_connections=True)
    except Exception:
        pass
    try:
        redis_client.close()
    except Exception:
        pass

atexit.register(close_redis_client)

try:
    print(f"Testing Redis connection ({os.getenv('REDIS_HOST', '127.0.0.1')}:{os.getenv('REDIS_PORT') or 6379})...")
    print(redis_client.ping())
    mem_info = redis_client.info("memory")
    print(
        f"[Redis] Memory: {mem_info.get('used_memory_human')} / {mem_info.get('maxmemory_human')} "
        f"(policy: {mem_info.get('maxmemory_policy')})"
    )
except Exception as e:
    print(f"Redis connection failed: {e}")



def get_cache(key: str):
    try:
        data = redis_client.get(key)
    except Exception as e:
        print(f"[Redis] get_cache error for {key}: {e}")
        return None

    if data:
        try:
            return json.loads(data)
        except json.JSONDecodeError as e:
            print(f"[Redis] JSON decode error for {key}: {e}")
            return None

    return None


MAX_CACHE_VALUE_BYTES = 512 * 1024  # 512 KB cap to prevent oversized payloads from exhausting Redis


def set_cache(key: str, value, ttl: int = 300) -> None:
    try:
        payload = json.dumps(value, default=str)
        payload_bytes = len(payload.encode("utf-8"))
        if payload_bytes > MAX_CACHE_VALUE_BYTES:
            print(f"[Redis] Skipping cache for {key}: payload {payload_bytes} bytes exceeds {MAX_CACHE_VALUE_BYTES} bytes")
            return None
        redis_client.setex(key, ttl, payload)
        print(f"[Redis] Successfully set cache for {key} (TTL: {ttl})")
    except Exception as e:
        print(f"[Redis] set_cache error for {key}: {e}")
        return None
    
def delete_cache_pattern(pattern: str):
    try:

        cursor = 0

        while True:

            cursor, keys = redis_client.scan(
                cursor=cursor,
                match=pattern,
                count=100
            )

            if keys:

                try:
                    redis_client.unlink(*keys)
                except Exception:
                    redis_client.delete(*keys)

            if cursor == 0:
                break

    except Exception:
        return None


def invalidate_user_caches(user_id: str):
    """
    Centralized, thread-safe cache invalidation function for a user.
    Purges all Redis keys (dashboard summary, module progress, training plans, tasks, rank, gamification)
    as well as Python in-memory L1 cache.
    """
    if not user_id:
        return
    try:
        redis_client.delete(f"dashboard_summary:{user_id}")
        redis_client.delete(f"user_max_role_level:{user_id}")
        delete_cache_pattern(f"user_company_access:{user_id}:*")
        delete_cache_pattern(f"dashboard_summary:{user_id}*")
        delete_cache_pattern(f"module_progress:{user_id}*")
        delete_cache_pattern(f"user_module_progress:{user_id}*")
        delete_cache_pattern(f"training_plan:{user_id}*")
        delete_cache_pattern(f"learning_plan:{user_id}*")
        delete_cache_pattern(f"user_rank:*{user_id}*")
        delete_cache_pattern(f"user_tasks:*{user_id}*")
        delete_cache_pattern(f"gamification:*{user_id}*")
        try:
            from routes.employee_dashboard import invalidate_dashboard_l1_cache
            invalidate_dashboard_l1_cache(user_id)
        except Exception:
            pass
        try:
            from routes.auth import invalidate_auth_me_l1_cache
            invalidate_auth_me_l1_cache(user_id)
        except Exception:
            pass
        # Invalidate company leaderboard ZSET if company_id is known
        try:
            user_comp = get_cache(f"user_company:{user_id}")
            if user_comp:
                invalidate_company_caches(user_comp)
        except Exception:
            pass
    except Exception as e:
        print(f"[Redis] invalidate_user_caches error for {user_id}: {e}")


def invalidate_dashboard_cache(user_id: str):
    """Alias for invalidate_user_caches for backward compatibility."""
    invalidate_user_caches(user_id)


def invalidate_employees_bootstrap_cache(company_id: str):
    """
    Invalidates the employees bootstrap cache for a company.
    """
    if not company_id:
        return
    try:
        redis_client.delete(f"employees_bootstrap:{company_id}")
        delete_cache_pattern(f"employees_bootstrap:{company_id}*")
        print(f"[Redis] Invalidated employees_bootstrap cache for company {company_id}")
    except Exception as e:
        print(f"[Redis] invalidate_employees_bootstrap_cache error for {company_id}: {e}")


def invalidate_company_caches(company_id: str):
    """
    Centralized, thread-safe cache invalidation function for company-wide static data.
    Purges company static cache, company leaderboards (ZSET and meta), module lists, dashboard summaries, and employee bootstrap.
    """
    if not company_id:
        return
    try:
        redis_client.delete(f"company_static:{company_id}")
        redis_client.delete("all_active_companies_light")
        redis_client.delete(f"leaderboard:zset:{company_id}")
        redis_client.delete(f"leaderboard:meta:{company_id}")
        delete_cache_pattern(f"company_leaderboard:{company_id}*")
        delete_cache_pattern(f"training_modules:{company_id}*")
        delete_cache_pattern("dashboard_summary:*")
        invalidate_employees_bootstrap_cache(company_id)
    except Exception as e:
        print(f"[Redis] invalidate_company_caches error for {company_id}: {e}")


def invalidate_company_dashboard_cache(company_id: str):
    """Alias for invalidate_company_caches for backward compatibility."""
    invalidate_company_caches(company_id)

