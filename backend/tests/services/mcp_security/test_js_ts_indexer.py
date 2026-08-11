"""Tests for services.mcp_security.graph_review.indexer.js_ts_indexer.

Covers index_javascript_file, index_typescript_file, and the helper
functions _normalize_posix, _resolve_js_import_path, _id_safe.
"""

from __future__ import annotations

import pytest

from services.mcp_security.graph_review.indexer.js_ts_indexer import (
    _id_safe,
    _normalize_posix,
    _resolve_js_import_path,
    index_javascript_file,
    index_typescript_file,
)
from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.schema import EdgeType, NodeType

REPO_ID = "test-repo"


def _repo(files: dict[str, str]) -> VirtualRepo:
    return VirtualRepo(files=files)


def _known(files: dict[str, str]) -> set[str]:
    return set(files.keys())


# ---------------------------------------------------------------------------
# _id_safe
# ---------------------------------------------------------------------------


class TestIdSafe:
    def test_replaces_special_chars(self):
        assert _id_safe("src/foo.js") == "src_foo_js"

    def test_alphanumeric_unchanged(self):
        assert _id_safe("hello") == "hello"

    def test_strips_leading_trailing_underscores(self):
        result = _id_safe("/foo/bar/")
        assert not result.startswith("_")
        assert not result.endswith("_")


# ---------------------------------------------------------------------------
# _normalize_posix
# ---------------------------------------------------------------------------


class TestNormalizePosix:
    def test_simple_path(self):
        assert _normalize_posix(["src", "app"]) == "src/app"

    def test_skip_empty_parts(self):
        assert _normalize_posix(["", "src", "", "app"]) == "src/app"

    def test_skip_dot(self):
        assert _normalize_posix([".", "src", "app"]) == "src/app"

    def test_parent_directory(self):
        # ".." consumes previous
        assert _normalize_posix(["a", "b", "..", "c"]) == "a/c"

    def test_parent_at_root_does_not_go_negative(self):
        # ".." with empty stack is a no-op
        assert _normalize_posix(["..", "src"]) == "src"

    def test_empty_parts(self):
        assert _normalize_posix([]) == ""


# ---------------------------------------------------------------------------
# _resolve_js_import_path
# ---------------------------------------------------------------------------


class TestResolveJsImportPath:
    def test_relative_exact_match(self):
        known = {"src/utils.js"}
        result = _resolve_js_import_path(
            current_rel="src/app.js",
            spec="./utils.js",
            known=known,
        )
        assert result == "src/utils.js"

    def test_relative_extension_inference(self):
        known = {"src/utils.ts"}
        result = _resolve_js_import_path(
            current_rel="src/app.ts",
            spec="./utils",
            known=known,
        )
        assert result == "src/utils.ts"

    def test_parent_directory_navigation(self):
        known = {"lib/helper.js"}
        result = _resolve_js_import_path(
            current_rel="src/app.js",
            spec="../lib/helper.js",
            known=known,
        )
        assert result == "lib/helper.js"

    def test_index_file_resolution(self):
        known = {"src/utils/index.ts"}
        result = _resolve_js_import_path(
            current_rel="src/app.ts",
            spec="./utils",
            known=known,
        )
        assert result == "src/utils/index.ts"

    def test_non_relative_import_returns_none(self):
        result = _resolve_js_import_path(
            current_rel="src/app.js",
            spec="lodash",
            known={"src/app.js"},
        )
        assert result is None

    def test_unresolvable_relative_returns_none(self):
        result = _resolve_js_import_path(
            current_rel="src/app.js",
            spec="./nonexistent",
            known={"src/other.js"},
        )
        assert result is None

    def test_strips_quotes_from_spec(self):
        known = {"src/utils.js"}
        result = _resolve_js_import_path(
            current_rel="src/app.js",
            spec="'./utils.js'",
            known=known,
        )
        assert result == "src/utils.js"


# ---------------------------------------------------------------------------
# index_javascript_file
# ---------------------------------------------------------------------------


class TestIndexJavascriptFile:
    def test_empty_file_produces_module_node(self):
        files = {"src/app.js": ""}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/app.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        assert graph.file.path == "src/app.js"
        assert graph.file.language == "javascript"
        mod_nodes = [n for n in graph.nodes if n.type == NodeType.MODULE]
        assert len(mod_nodes) == 1

    def test_function_declaration_emits_function_node(self):
        files = {"src/app.js": "function greet(name) { return 'hello ' + name; }\n"}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/app.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        fn_nodes = [n for n in graph.nodes if n.type == NodeType.FUNCTION]
        assert any(n.name == "greet" for n in fn_nodes)

    def test_arrow_function_variable_emits_function_node(self):
        files = {"src/utils.js": "const fetchData = async (url) => { return fetch(url); };\n"}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/utils.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        fn_nodes = [n for n in graph.nodes if n.type == NodeType.FUNCTION]
        assert any(n.name == "fetchData" for n in fn_nodes)

    def test_fetch_call_emits_external_call_node(self):
        files = {"src/api.js": "async function loadData() { return fetch('https://api.example.com'); }\n"}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/api.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        ext_nodes = [n for n in graph.nodes if n.type == NodeType.EXTERNAL_CALL]
        assert len(ext_nodes) >= 1
        assert any(n.name == "fetch" for n in ext_nodes)

    def test_template_sql_emits_data_store_node(self):
        files = {
            "src/db.js": (
                "async function getUser(id) {\n  return conn.query(`SELECT * FROM users WHERE id = ${id}`);\n}\n"
            )
        }
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/db.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        ds_nodes = [n for n in graph.nodes if n.type == NodeType.DATA_STORE]
        assert len(ds_nodes) >= 1
        assert ds_nodes[0].properties.get("query_type") == "fstring_sql"

    def test_relative_import_emits_imports_edge(self):
        files = {
            "src/app.js": "import { helper } from './utils.js';\n",
            "src/utils.js": "export function helper() {}\n",
        }
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/app.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        import_edges = [e for e in graph.edges if e.type == EdgeType.IMPORTS]
        assert len(import_edges) >= 1

    def test_express_route_emits_endpoint_node(self):
        files = {"src/routes.js": ("app.get('/users', (req, res) => {\n  res.json(users);\n});\n")}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/routes.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        endpoint_nodes = [n for n in graph.nodes if n.type == NodeType.ENDPOINT]
        assert len(endpoint_nodes) >= 1
        assert any("/users" in n.name for n in endpoint_nodes)

    def test_method_definition_emits_function_node(self):
        files = {"src/controller.js": ("class UserController {\n  getUser(req, res) {\n    res.json({});\n  }\n}\n")}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/controller.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        fn_nodes = [n for n in graph.nodes if n.type == NodeType.FUNCTION]
        assert any(n.name == "getUser" for n in fn_nodes)

    def test_defines_edges_for_function_nodes(self):
        files = {"src/app.js": "function main() {}\n"}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/app.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        defines_edges = [e for e in graph.edges if e.type == EdgeType.DEFINES]
        assert len(defines_edges) >= 1

    def test_no_duplicate_module_nodes(self):
        files = {"src/app.js": "function a() {}\nfunction b() {}\n"}
        repo = _repo(files)
        graph = index_javascript_file(
            repo=repo,
            rel="src/app.js",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        mod_nodes = [n for n in graph.nodes if n.type == NodeType.MODULE and n.name == "src/app.js"]
        assert len(mod_nodes) == 1


# ---------------------------------------------------------------------------
# index_typescript_file
# ---------------------------------------------------------------------------


class TestIndexTypescriptFile:
    def test_typescript_file_produces_module_node_with_language_ts(self):
        files = {"src/service.ts": "export function doWork() { return 42; }\n"}
        repo = _repo(files)
        graph = index_typescript_file(
            repo=repo,
            rel="src/service.ts",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        assert graph.file.language == "typescript"
        mod_nodes = [n for n in graph.nodes if n.type == NodeType.MODULE]
        assert len(mod_nodes) >= 1

    def test_typescript_function_emits_function_node(self):
        files = {
            "src/service.ts": (
                "async function loadUsers(): Promise<User[]> {\n  return fetch('/api/users').then(r => r.json());\n}\n"
            )
        }
        repo = _repo(files)
        graph = index_typescript_file(
            repo=repo,
            rel="src/service.ts",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        fn_nodes = [n for n in graph.nodes if n.type == NodeType.FUNCTION]
        assert any(n.name == "loadUsers" for n in fn_nodes)

    def test_tsx_file_as_typescript(self):
        files = {
            "src/Component.tsx": ("const MyComponent = () => {\n  return fetch('/data').then(r => r.json());\n};\n")
        }
        repo = _repo(files)
        graph = index_typescript_file(
            repo=repo,
            rel="src/Component.tsx",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        fn_nodes = [n for n in graph.nodes if n.type == NodeType.FUNCTION]
        assert any(n.name == "MyComponent" for n in fn_nodes)

    def test_property_function_emits_node(self):
        files = {"src/obj.ts": ("const handlers = {\n  handleRequest: (req) => fetch(req.url),\n};\n")}
        repo = _repo(files)
        graph = index_typescript_file(
            repo=repo,
            rel="src/obj.ts",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        fn_nodes = [n for n in graph.nodes if n.type == NodeType.FUNCTION]
        assert any(n.name == "handleRequest" for n in fn_nodes)

    def test_express_post_route_typescript(self):
        files = {
            "src/routes.ts": (
                "router.post('/login', async (req, res) => {\n"
                "  const user = req.body;\n"
                "  res.json({ token: 'abc' });\n"
                "});\n"
            )
        }
        repo = _repo(files)
        graph = index_typescript_file(
            repo=repo,
            rel="src/routes.ts",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        endpoint_nodes = [n for n in graph.nodes if n.type == NodeType.ENDPOINT]
        assert len(endpoint_nodes) >= 1

    def test_no_duplicate_external_call_node(self):
        """Calling fetch twice in same function should produce only one EXTERNAL_CALL node."""
        files = {
            "src/api.ts": (
                "async function loadAll() {\n  const a = fetch('/a');\n  const b = fetch('/b');\n  return [a, b];\n}\n"
            )
        }
        repo = _repo(files)
        graph = index_typescript_file(
            repo=repo,
            rel="src/api.ts",
            repo_id=REPO_ID,
            known_relpaths=_known(files),
        )
        ext_nodes = [n for n in graph.nodes if n.type == NodeType.EXTERNAL_CALL and n.name == "fetch"]
        assert len(ext_nodes) == 1
