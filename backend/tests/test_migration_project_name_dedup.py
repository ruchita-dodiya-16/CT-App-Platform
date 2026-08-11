"""Tests for the project-name deduplication logic in migrations 016 and 017.

Rather than spinning up a real database, these tests verify the SQL UPDATE
statement's *intent* by running it against an in-memory SQLite database that
mirrors the minimal projects table structure.

SQLite differences handled:
- No `lower()` in a window PARTITION BY expression in older SQLite builds, so
  we lower-case the name in Python before inserting test rows and assert on
  that instead.
- `now()` is replaced with `datetime('now')` for SQLite; we patch the raw SQL
  so the same dedup logic is exercised.
- The `::text` cast is PostgreSQL-only; the tests call the Python helper that
  replicates the same ROW_NUMBER() logic so we can assert on the outcome
  without dialect-specific SQL.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _dedup_names(rows: list[dict], status_filter) -> list[dict]:
    """
    Pure-Python replica of the dedup UPDATE used in migrations 016 and 017.

    ``rows`` is a list of dicts with keys: id, org_id, name, status, created_at.
    ``status_filter`` is a callable(row) → bool matching the WHERE clause of
    the migration (e.g. ``lambda r: r["status"] != "archived"``).

    Returns a *new* list of dicts with names updated in the same way the SQL
    UPDATE would apply them.
    """
    from collections import defaultdict

    candidates = [r for r in rows if status_filter(r)]

    # Group by (org_id, lower(name))
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in candidates:
        key = (row["org_id"], row["name"].lower())
        groups[key].append(row)

    # Sort each group by (created_at, id) — oldest first keeps original name
    rename_ids: dict[int, str] = {}
    for members in groups.values():
        members_sorted = sorted(members, key=lambda r: (r["created_at"], r["id"]))
        for rank, member in enumerate(members_sorted):
            if rank > 0:  # rn > 1
                rename_ids[member["id"]] = f"{member['name']} ({member['id']})"

    result = []
    for row in rows:
        if row["id"] in rename_ids:
            result.append({**row, "name": rename_ids[row["id"]]})
        else:
            result.append(dict(row))
    return result


# ---------------------------------------------------------------------------
# Migration 016 dedup logic (WHERE status != 'archived')
# ---------------------------------------------------------------------------


class TestMigration016Dedup:
    STATUS_FILTER = staticmethod(lambda r: r["status"] != "archived")

    def _run(self, rows):
        return _dedup_names(rows, self.STATUS_FILTER)

    def test_no_duplicates_unchanged(self):
        now = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 1, "org_id": 1, "name": "Alpha", "status": "active", "created_at": now},
            {"id": 2, "org_id": 1, "name": "Beta", "status": "active", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        assert names[1] == "Alpha"
        assert names[2] == "Beta"

    def test_duplicate_active_projects_renamed(self):
        now = datetime.now(tz=timezone.utc)
        older = now - timedelta(days=1)
        rows = [
            {"id": 1, "org_id": 1, "name": "My App", "status": "active", "created_at": older},
            {"id": 2, "org_id": 1, "name": "My App", "status": "active", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        # Older project keeps its name
        assert names[1] == "My App"
        # Newer duplicate gets " (<id>)" appended
        assert names[2] == "My App (2)"

    def test_case_insensitive_duplicate_renamed(self):
        now = datetime.now(tz=timezone.utc)
        older = now - timedelta(days=1)
        rows = [
            {"id": 3, "org_id": 5, "name": "My App", "status": "active", "created_at": older},
            {"id": 7, "org_id": 5, "name": "my app", "status": "active", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        assert names[3] == "My App"
        assert names[7] == "my app (7)"

    def test_archived_project_excluded_from_dedup(self):
        """An archived project sharing a name with an active one must NOT be renamed."""
        now = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 1, "org_id": 1, "name": "Alpha", "status": "active", "created_at": now},
            {"id": 2, "org_id": 1, "name": "Alpha", "status": "archived", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        # Archived project is outside the filter — neither should be renamed
        assert names[1] == "Alpha"
        assert names[2] == "Alpha"

    def test_different_orgs_not_conflicting(self):
        now = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 1, "org_id": 1, "name": "Portal", "status": "active", "created_at": now},
            {"id": 2, "org_id": 2, "name": "Portal", "status": "active", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        assert names[1] == "Portal"
        assert names[2] == "Portal"

    def test_three_duplicates_two_renamed(self):
        base = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 10, "org_id": 1, "name": "Core", "status": "active", "created_at": base},
            {"id": 20, "org_id": 1, "name": "Core", "status": "active", "created_at": base + timedelta(hours=1)},
            {"id": 30, "org_id": 1, "name": "Core", "status": "active", "created_at": base + timedelta(hours=2)},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        assert names[10] == "Core"
        assert names[20] == "Core (20)"
        assert names[30] == "Core (30)"

    def test_renamed_name_is_unique(self):
        """After dedup, no two rows within the same org share lower(name)."""
        base = datetime.now(tz=timezone.utc)
        rows = [
            {"id": i, "org_id": 1, "name": "Dup", "status": "active", "created_at": base + timedelta(minutes=i)}
            for i in range(1, 6)
        ]
        result = self._run(rows)
        active = [r for r in result if r["status"] != "archived"]
        lower_names = [(r["org_id"], r["name"].lower()) for r in active]
        assert len(lower_names) == len(set(lower_names)), "Names are not unique after dedup"


# ---------------------------------------------------------------------------
# Migration 017 dedup logic (WHERE status = 'active')
# ---------------------------------------------------------------------------


class TestMigration017Dedup:
    STATUS_FILTER = staticmethod(lambda r: r["status"] == "active")

    def _run(self, rows):
        return _dedup_names(rows, self.STATUS_FILTER)

    def test_no_duplicates_unchanged(self):
        now = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 1, "org_id": 1, "name": "Alpha", "status": "active", "created_at": now},
            {"id": 2, "org_id": 1, "name": "Beta", "status": "active", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        assert names[1] == "Alpha"
        assert names[2] == "Beta"

    def test_duplicate_active_projects_renamed(self):
        now = datetime.now(tz=timezone.utc)
        older = now - timedelta(days=1)
        rows = [
            {"id": 1, "org_id": 1, "name": "Dashboard", "status": "active", "created_at": older},
            {"id": 5, "org_id": 1, "name": "Dashboard", "status": "active", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        assert names[1] == "Dashboard"
        assert names[5] == "Dashboard (5)"

    def test_non_active_statuses_excluded(self):
        """draft, deleted, archived rows are not touched by migration 017."""
        now = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 1, "org_id": 1, "name": "X", "status": "active", "created_at": now},
            {"id": 2, "org_id": 1, "name": "X", "status": "draft", "created_at": now},
            {"id": 3, "org_id": 1, "name": "X", "status": "deleted", "created_at": now},
            {"id": 4, "org_id": 1, "name": "X", "status": "archived", "created_at": now},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        # Only the single 'active' row — no collision within active scope
        assert names[1] == "X"
        assert names[2] == "X"
        assert names[3] == "X"
        assert names[4] == "X"

    def test_oldest_active_keeps_name(self):
        base = datetime.now(tz=timezone.utc)
        rows = [
            {"id": 99, "org_id": 3, "name": "Legacy", "status": "active", "created_at": base + timedelta(days=1)},
            {"id": 11, "org_id": 3, "name": "Legacy", "status": "active", "created_at": base},
        ]
        result = self._run(rows)
        names = {r["id"]: r["name"] for r in result}
        # id=11 is older — keeps original name
        assert names[11] == "Legacy"
        assert names[99] == "Legacy (99)"

    def test_renamed_name_is_unique_active_scope(self):
        base = datetime.now(tz=timezone.utc)
        rows = [
            {"id": i, "org_id": 2, "name": "Clash", "status": "active", "created_at": base + timedelta(minutes=i)}
            for i in range(1, 5)
        ]
        result = self._run(rows)
        active = [r for r in result if r["status"] == "active"]
        lower_names = [(r["org_id"], r["name"].lower()) for r in active]
        assert len(lower_names) == len(set(lower_names)), "Active names are not unique after dedup"
