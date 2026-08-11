"""
Async utilities for running sync code in async context.

Prevents blocking the event loop when calling synchronous
database or external service operations.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from typing import Callable, TypeVar

T = TypeVar("T")

# Thread pool for blocking operations
# Size matches DB pool to avoid bottleneck
_executor = ThreadPoolExecutor(max_workers=20, thread_name_prefix="async_db_")


async def run_sync(func: Callable[..., T], *args, **kwargs) -> T:
    """
    Run synchronous function in thread pool.

    Use for database operations in async context to avoid
    blocking the event loop.

    Usage:
        user = await run_sync(AuthService.get_user_by_id, user_id)
    """
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(_executor, lambda: func(*args, **kwargs))


def async_wrap(func: Callable[..., T]) -> Callable[..., T]:
    """
    Decorator to make sync function async-compatible.

    Usage:
        @async_wrap
        def get_user(user_id: int) -> dict:
            session = SessionLocal()
            ...

        # Now can be awaited
        user = await get_user(123)
    """

    @wraps(func)
    async def wrapper(*args, **kwargs):
        return await run_sync(func, *args, **kwargs)

    return wrapper


def shutdown_executor():
    """Shutdown thread pool on application exit."""
    _executor.shutdown(wait=True)
