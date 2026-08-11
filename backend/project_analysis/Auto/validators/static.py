from __future__ import annotations

import ast
import builtins
import importlib.util


def _parse_python(code: str) -> ast.AST | None:
    try:
        return ast.parse(code)
    except SyntaxError:
        return None


def _collect_name_state(tree: ast.AST) -> tuple[set[str], set[str], set[str]]:
    assigned: set[str] = set()
    imported: set[str] = set()
    loaded: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Store):
                assigned.add(node.id)
            elif isinstance(node.ctx, ast.Load):
                loaded.add(node.id)
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                assigned.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            for arg in (
                list(node.args.posonlyargs)
                + list(node.args.args)
                + list(node.args.kwonlyargs)
            ):
                assigned.add(arg.arg)
            if node.args.vararg:
                assigned.add(node.args.vararg.arg)
            if node.args.kwarg:
                assigned.add(node.args.kwarg.arg)
    return assigned, imported, loaded


def _unresolved_names(assigned: set[str], imported: set[str], loaded: set[str]) -> set[str]:
    builtin_names = set(dir(builtins))
    return {name for name in loaded if name not in assigned and name not in imported and name not in builtin_names}


def _missing_import_roots(tree: ast.AST) -> set[str]:
    missing: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                module_name = alias.name.split(".")[0]
                if importlib.util.find_spec(module_name) is None:
                    missing.add(module_name)
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                continue
            if node.module:
                module_name = node.module.split(".")[0]
                if importlib.util.find_spec(module_name) is None:
                    missing.add(module_name)
    return missing


def _python_static_check(original_code: str, modified_code: str) -> bool:
    original_tree = _parse_python(original_code)
    modified_tree = _parse_python(modified_code)
    if modified_tree is None:
        return False
    missing_original = _missing_import_roots(original_tree) if original_tree else set()
    missing_modified = _missing_import_roots(modified_tree)
    # Allow pre-existing unavailable imports; block only newly introduced ones.
    if missing_modified - missing_original:
        return False

    orig_assigned, orig_imported, orig_loaded = (
        _collect_name_state(original_tree) if original_tree else (set(), set(), set())
    )
    mod_assigned, mod_imported, mod_loaded = _collect_name_state(modified_tree)
    unresolved_original = _unresolved_names(orig_assigned, orig_imported, orig_loaded)
    unresolved_modified = _unresolved_names(mod_assigned, mod_imported, mod_loaded)
    introduced_unresolved = unresolved_modified - unresolved_original
    if introduced_unresolved:
        return False
    if "os.getenv(" in modified_code and "os" not in mod_imported:
        return False
    return True


def run_static_validation(language: str, original_code: str, modified_code: str) -> bool:
    if language == "python":
        return _python_static_check(original_code, modified_code)
    return True
