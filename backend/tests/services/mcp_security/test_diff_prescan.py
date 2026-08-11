import pytest

from services.mcp_security.diff_prescan import scan


def test_detects_orm_parameterized_query():
    diff = "@@ -1 +1 @@\n+ db.query(User).filter(User.id == user_id)"
    res = scan(diff)
    assert res["orm_parameterized"] is True


def test_detects_string_concat_sql():
    diff = "@@ -1 +1 @@\n+ query = 'SELECT * FROM users WHERE id = ' + user_id"
    res = scan(diff)
    assert res["sql_concat_detected"] is True


def test_detects_bearer_auth():
    diff = "@@ -1 +1 @@\n+ Authorization: Bearer token"
    res = scan(diff)
    assert res["bearer_auth_in_diff"] is True


def test_detects_object_id_in_path():
    diff = "@@ -1 +1 @@\n+ @app.get('/users/{user_id}')"
    res = scan(diff)
    assert res["object_id_in_path"] is True


def test_detects_aws_secret_pattern():
    diff = "@@ -1 +1 @@\n+ AWS_ACCESS_KEY_ID=AKIAIOSFODNN7EXAMPLE"
    res = scan(diff)
    assert len(res["secrets_detected"]) > 0
    assert res["secrets_detected"][0]["kind"] == "aws_key"


def test_detects_sk_api_key_pattern():
    diff = "@@ -1 +1 @@\n+ token = 'sk-abcdefghijklmnopqrst'"
    res = scan(diff)
    kinds = {h["kind"] for h in res["secrets_detected"]}
    assert "api_key" in kinds


def test_hunk_split_at_at_at():
    diff = "@@ -1 +1 @@\n+ a\n@@ -2 +2 @@\n+ b"
    res = scan(diff)
    assert len(res["hunks"]) == 2
