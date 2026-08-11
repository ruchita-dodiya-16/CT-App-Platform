"""Tests for shared.diff_utils."""

from shared.diff_utils import added_lines, parse_unified_diff, removed_lines

SAMPLE_DIFF = """\
diff --git a/foo.py b/foo.py
--- a/foo.py
+++ b/foo.py
@@ -1,3 +1,4 @@
 line1
-old_line
+new_line
+extra_line
 line3
"""


class TestParseUnifiedDiff:
    def test_parses_one_file(self):
        files = parse_unified_diff(SAMPLE_DIFF)
        assert len(files) == 1
        assert files[0].old_path == "foo.py"
        assert files[0].new_path == "foo.py"

    def test_hunk_count(self):
        files = parse_unified_diff(SAMPLE_DIFF)
        assert len(files[0].hunks) == 1


class TestAddedRemoved:
    def test_added(self):
        files = parse_unified_diff(SAMPLE_DIFF)
        added = added_lines(files[0])
        assert "new_line" in added
        assert "extra_line" in added

    def test_removed(self):
        files = parse_unified_diff(SAMPLE_DIFF)
        removed = removed_lines(files[0])
        assert "old_line" in removed


NEW_FILE_DIFF = """\
diff --git a/new.py b/new.py
--- /dev/null
+++ b/new.py
@@ -0,0 +1,2 @@
+line1
+line2
"""


class TestNewFile:
    def test_is_new(self):
        files = parse_unified_diff(NEW_FILE_DIFF)
        assert files[0].is_new is True


class TestCommentableLines:
    def test_commentable_line_map(self):
        from shared.diff_utils import commentable_line_map

        diff = (
            "diff --git a/src/db.py b/src/db.py\n"
            "--- a/src/db.py\n"
            "+++ b/src/db.py\n"
            "@@ -10,3 +10,4 @@\n"
            " context10\n"
            "-removed\n"
            "+added11\n"
            "+added12\n"
            " context13\n"
        )
        m = commentable_line_map(diff)
        assert "src/db.py" in m
        # New side covers lines 10, 11, 12, 13 (context + added).
        assert m["src/db.py"] == {10, 11, 12, 13}

    def test_deleted_file_excluded(self):
        from shared.diff_utils import commentable_line_map

        diff = "diff --git a/gone.py b/gone.py\n--- a/gone.py\n+++ /dev/null\n@@ -1,2 +0,0 @@\n-line1\n-line2\n"
        assert commentable_line_map(diff) == {}

    def test_new_file_all_added_lines(self):
        from shared.diff_utils import commentable_line_map

        m = commentable_line_map(NEW_FILE_DIFF)
        assert m == {"new.py": {1, 2}}
