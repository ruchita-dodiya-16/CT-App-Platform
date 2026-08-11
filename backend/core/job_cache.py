"""
Write-through cache for job status updates.

This provides fast access to job status without hitting the database on every poll.
Cache entries expire automatically to prevent stale data.
"""

import json
from typing import Any, Dict, Optional

from core.redis_pool import get_redis

# Cache TTL: 5 minutes (300 seconds)
CACHE_TTL = 300


def cache_job_status(job_id: int, status: str, progress: int, message: Optional[str] = None) -> None:
    """
    Cache job status in Redis for fast polling access.

    This is a write-through cache - called whenever job status is updated.
    """
    try:
        redis = get_redis()
        cache_key = f"job_status:{job_id}"

        data = {
            "job_id": job_id,
            "status": status,
            "progress": progress,
            "message": message,
        }

        # Store in Redis with TTL
        redis.setex(cache_key, CACHE_TTL, json.dumps(data))
    except Exception as e:
        # Don't fail the job if cache fails
        print(f"Cache write failed for job {job_id}: {e}")


def get_cached_job_status(job_id: int) -> Optional[Dict[str, Any]]:
    """
    Get job status from cache.

    Returns None if not in cache (cache miss).
    """
    try:
        redis = get_redis()
        cache_key = f"job_status:{job_id}"

        data = redis.get(cache_key)
        if data:
            return json.loads(data)
        return None
    except Exception as e:
        print(f"Cache read failed for job {job_id}: {e}")
        return None


def invalidate_job_cache(job_id: int) -> None:
    """
    Invalidate (delete) job status from cache.

    Called when job is completed/failed to ensure fresh data from DB.
    """
    try:
        redis = get_redis()
        cache_key = f"job_status:{job_id}"
        redis.delete(cache_key)
    except Exception as e:
        print(f"Cache invalidation failed for job {job_id}: {e}")
