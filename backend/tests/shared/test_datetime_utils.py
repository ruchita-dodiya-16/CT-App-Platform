"""Tests for shared.datetime_utils."""

from datetime import datetime, timedelta, timezone

from shared.datetime_utils import add_seconds, from_iso, relative_time, seconds_until, to_iso, utcnow


class TestUtcnow:
    def test_returns_aware(self):
        dt = utcnow()
        assert dt.tzinfo is not None

    def test_is_utc(self):
        dt = utcnow()
        assert dt.tzinfo == timezone.utc


class TestToIso:
    def test_none(self):
        assert to_iso(None) is None

    def test_datetime(self):
        dt = datetime(2026, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        assert to_iso(dt) == "2026-01-01T12:00:00+00:00"


class TestFromIso:
    def test_with_tz(self):
        dt = from_iso("2026-01-01T12:00:00+00:00")
        assert dt.tzinfo is not None

    def test_without_tz(self):
        dt = from_iso("2026-01-01T12:00:00")
        assert dt.tzinfo == timezone.utc


class TestRelativeTime:
    def test_just_now(self):
        assert relative_time(utcnow()) == "just now"

    def test_minutes_ago(self):
        dt = utcnow() - timedelta(minutes=5)
        assert "5 minutes ago" == relative_time(dt)

    def test_hours_ago(self):
        dt = utcnow() - timedelta(hours=3)
        assert "3 hours ago" == relative_time(dt)

    def test_days_ago(self):
        dt = utcnow() - timedelta(days=2)
        assert "2 days ago" == relative_time(dt)


class TestSecondsUntil:
    def test_future(self):
        dt = utcnow() + timedelta(seconds=60)
        assert 58 <= seconds_until(dt) <= 62

    def test_past(self):
        dt = utcnow() - timedelta(seconds=60)
        assert seconds_until(dt) < 0


class TestAddSeconds:
    def test_add(self):
        dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
        result = add_seconds(dt, 3600)
        assert result.hour == 1
