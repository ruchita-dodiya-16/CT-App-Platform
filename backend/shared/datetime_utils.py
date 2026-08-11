"""ISO formatting, timezone helpers, and relative-time utilities."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional


def utcnow() -> datetime:
    """Return a timezone-aware UTC ``datetime``."""
    return datetime.now(tz=timezone.utc)


def to_iso(dt: Optional[datetime]) -> Optional[str]:
    """Format a datetime as ISO-8601 string, or ``None``."""
    if dt is None:
        return None
    return dt.isoformat()


def from_iso(text: str) -> datetime:
    """Parse an ISO-8601 string to a timezone-aware datetime."""
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def relative_time(dt: datetime) -> str:
    """Return a human-readable relative-time string like '3 hours ago'."""
    now = utcnow()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    delta = now - dt
    seconds = int(delta.total_seconds())
    if seconds < 0:
        return "in the future"
    if seconds < 60:
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''} ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} hour{'s' if hours != 1 else ''} ago"
    days = hours // 24
    if days < 30:
        return f"{days} day{'s' if days != 1 else ''} ago"
    months = days // 30
    return f"{months} month{'s' if months != 1 else ''} ago"


def seconds_until(dt: datetime) -> int:
    """Return the number of seconds until *dt* (negative if in the past)."""
    now = utcnow()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return int((dt - now).total_seconds())


def add_seconds(dt: datetime, seconds: int) -> datetime:
    """Add *seconds* to *dt*."""
    return dt + timedelta(seconds=seconds)
