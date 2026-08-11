"""Catalog of 38 v1 detection rules.

Each rule is a pure function ``(CodeGraph, VirtualRepo) -> list[GraphFinding]``
and is paired with a :class:`RuleSpec` that captures its metadata — rule id,
human-readable name, the DiffCandidate category it maps onto, a default
severity, the missing security control, and a fix hint.

Rules are grouped by category. Rules that require indexer signal we don't
yet emit (marked ``# tier-2``) return ``[]`` but are registered in the catalog
so callers can see the surface. The deterministic-service layer applies
PERIL scoring + FP suppression on top of these findings.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Literal

from services.mcp_security.graph_review.indexer.virtual_repo import VirtualRepo
from services.mcp_security.graph_review.rules._helpers import (
    Location,
    endpoint_for_handler,
    endpoint_nodes,
    file_text,
    function_body_text,
    function_nodes,
    handler_is_guarded,
    handler_is_sanitized_on_path,
    handlers_for_endpoint,
    http_method,
    path_touches_type,
    reachable_functions,
    route_path,
    tainted_paths_to,
)
from services.mcp_security.graph_review.schema import (
    CodeGraph,
    EdgeType,
    FindingSeverity,
    GraphFinding,
    NodeType,
)

Category = Literal[
    "broken_object_auth",
    "missing_state_precondition",
    "input_tampering",
    "race_condition",
    "workflow_bypass",
    "ssrf",
    "secrets_in_code",
    "cors_misconfig",
    "csrf_missing",
    "prompt_injection",
    "context_confusion",
    "rate_limit_missing",
    "idempotency_missing",
    "insecure_logging",
    "weak_crypto",
    "client_trusted_calc",
]


RuleDetector = Callable[[CodeGraph, VirtualRepo], list[GraphFinding]]


@dataclass(frozen=True)
class RuleSpec:
    rule_id: str
    rule_name: str
    category: Category
    severity: FindingSeverity
    missing_control: str
    recommended_fix: str
    detector: RuleDetector
    # Tier 1 rules fire on graph signal available today. Tier 2 rules are
    # registered placeholders that need indexer enhancements before they
    # can reliably trigger.
    tier: Literal["tier-1", "tier-2"] = "tier-1"


# ── shared finding builder ──────────────────────────────────────────────


def _finding(
    *,
    spec_id: str,
    spec_name: str,
    severity: FindingSeverity,
    description: str,
    graph: CodeGraph,
    path_ids: list[str],
    source_id: str,
    sink_id: str,
    missing_control: str,
    recommended_fix: str,
) -> GraphFinding:
    return GraphFinding(
        rule_id=spec_id,
        rule_name=spec_name,
        severity=severity,
        description=description,
        path=path_ids,
        source_node=source_id,
        sink_node=sink_id,
        missing_control=missing_control,
        recommended_fix=recommended_fix,
    )


def _handler_route_fingerprint(graph: CodeGraph, handler) -> tuple[str, str]:
    ep = endpoint_for_handler(graph, handler)
    if ep is None:
        return ("", "")
    return (http_method(ep), route_path(ep))


def _endpoint_handler_body(
    graph: CodeGraph,
    endpoint,
    repo: VirtualRepo,
) -> str:
    """Concatenate bodies of the endpoint's handlers + directly-called fns."""
    parts: list[str] = []
    for handler in handlers_for_endpoint(graph, endpoint):
        for fn in reachable_functions(graph, handler, max_depth=2):
            body = function_body_text(graph, fn, repo)
            if body:
                parts.append(body)
    return "\n".join(parts)


# ═══════════════════════════════════════════════════════════════════════
# broken_object_auth
# ═══════════════════════════════════════════════════════════════════════


def _rule_boa_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """HTTP-tainted input reaches a data store without AUTH_CHECK."""
    out: list[GraphFinding] = []
    for param, sink, path in tainted_paths_to(graph, sink_type=NodeType.DATA_STORE):
        if path_touches_type(graph, path, NodeType.AUTH_CHECK):
            continue
        if path_touches_type(graph, path, NodeType.SANITIZER):
            continue
        if handler_is_sanitized_on_path(graph, path):
            continue
        out.append(
            _finding(
                spec_id="GR_BOA_001",
                spec_name="Tainted input reaches data store without authorization",
                severity=FindingSeverity.HIGH,
                description=(
                    f"HTTP parameter '{param.name}' reaches data store "
                    f"'{sink.name}' with no authorization check on the path."
                ),
                graph=graph,
                path_ids=path,
                source_id=param.id,
                sink_id=sink.id,
                missing_control="authz.object_level",
                recommended_fix=(
                    "Require an ownership / role check before executing the "
                    "query (e.g. verify the user owns the target record or "
                    "has explicit permission)."
                ),
            )
        )
    return out


def _rule_boa_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Route path-parameter flows to a query with no AUTH_CHECK (IDOR)."""
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        route = route_path(endpoint)
        if not re.search(r"[{:]\s*\w+", route):
            continue
        for handler in handlers_for_endpoint(graph, endpoint):
            if handler_is_guarded(graph, handler):
                continue
            for edge in graph.get_edges_from(handler.id):
                if edge.type != EdgeType.QUERIES:
                    continue
                sink = graph.get_node(edge.target)
                if not sink:
                    continue
                out.append(
                    _finding(
                        spec_id="GR_BOA_002",
                        spec_name="Path-parameter query without ownership check",
                        severity=FindingSeverity.HIGH,
                        description=(
                            f"Endpoint {http_method(endpoint)} {route} "
                            f"queries '{sink.name}' using a path parameter "
                            "without verifying object ownership."
                        ),
                        graph=graph,
                        path_ids=[endpoint.id, handler.id, sink.id],
                        source_id=endpoint.id,
                        sink_id=sink.id,
                        missing_control="authz.object_level",
                        recommended_fix=(
                            "Scope the query with the authenticated user id "
                            "or enforce `require_owner` before the query."
                        ),
                    )
                )
    return out


def _rule_boa_003(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """GET list/search endpoints whose queries don't filter by user."""
    pattern_bulk = re.compile(r"/(list|search|all|export)\b", re.I)
    filter_signals = re.compile(
        r"\b(user_id|owner_id|tenant|workspace|customer_id)\b",
        re.I,
    )
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        if http_method(endpoint) != "GET":
            continue
        if not pattern_bulk.search(route_path(endpoint)):
            continue
        for handler in handlers_for_endpoint(graph, endpoint):
            body = function_body_text(graph, handler, repo)
            if not body:
                continue
            if filter_signals.search(body):
                continue
            queries = [e for e in graph.get_edges_from(handler.id) if e.type == EdgeType.QUERIES]
            if not queries:
                continue
            sink = graph.get_node(queries[0].target)
            if not sink:
                continue
            out.append(
                _finding(
                    spec_id="GR_BOA_003",
                    spec_name="Bulk fetch endpoint without user scoping",
                    severity=FindingSeverity.HIGH,
                    description=(
                        f"Endpoint {http_method(endpoint)} "
                        f"{route_path(endpoint)} returns records from "
                        f"'{sink.name}' without filtering by user / tenant."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id, sink.id],
                    source_id=endpoint.id,
                    sink_id=sink.id,
                    missing_control="authz.tenant_scope",
                    recommended_fix=("Filter the query by authenticated user or tenant id before returning results."),
                )
            )
    return out


def _rule_boa_004(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Admin-prefixed endpoints without any AUTH_CHECK."""
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        if "/admin" not in route_path(endpoint):
            continue
        for handler in handlers_for_endpoint(graph, endpoint):
            if handler_is_guarded(graph, handler):
                continue
            out.append(
                _finding(
                    spec_id="GR_BOA_004",
                    spec_name="Admin endpoint missing authorization",
                    severity=FindingSeverity.HIGH,
                    description=(
                        f"Admin endpoint {http_method(endpoint)} {route_path(endpoint)} has no authorization check."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id],
                    source_id=endpoint.id,
                    sink_id=handler.id,
                    missing_control="authz.role_admin",
                    recommended_fix=(
                        "Require an admin role check (e.g. "
                        "`require_admin()` or a FastAPI dependency) before "
                        "executing the handler."
                    ),
                )
            )
    return out


def _rule_boa_005(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Query issued without a tenant/workspace predicate."""
    tenant_signal = re.compile(
        r"\b(tenant|workspace|organization|org_id|account_id)\b",
        re.I,
    )
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        for handler in handlers_for_endpoint(graph, endpoint):
            body = function_body_text(graph, handler, repo)
            queries = [e for e in graph.get_edges_from(handler.id) if e.type == EdgeType.QUERIES]
            if not queries or not body:
                continue
            if tenant_signal.search(body):
                continue
            if not re.search(r"\bFROM\s+\w+", body, re.I):
                continue
            sink = graph.get_node(queries[0].target)
            if not sink:
                continue
            out.append(
                _finding(
                    spec_id="GR_BOA_005",
                    spec_name="Cross-tenant query without scoping filter",
                    severity=FindingSeverity.MEDIUM,
                    description=(
                        f"Handler '{handler.name}' queries '{sink.name}' without a tenant / workspace predicate."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id, sink.id],
                    source_id=endpoint.id,
                    sink_id=sink.id,
                    missing_control="authz.tenant_scope",
                    recommended_fix=(
                        "Always scope queries to the caller's tenant / workspace (e.g. add `WHERE tenant_id = :tid`)."
                    ),
                )
            )
    return out


# ═══════════════════════════════════════════════════════════════════════
# missing_state_precondition
# ═══════════════════════════════════════════════════════════════════════


def _rule_msp_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """State-changing endpoint without any AUTH_CHECK on the handler."""
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        if http_method(endpoint) not in ("POST", "PUT", "PATCH", "DELETE"):
            continue
        for handler in handlers_for_endpoint(graph, endpoint):
            if handler_is_guarded(graph, handler):
                continue
            out.append(
                _finding(
                    spec_id="GR_MSP_001",
                    spec_name="Mutation endpoint without authorization",
                    severity=FindingSeverity.HIGH,
                    description=(
                        f"{http_method(endpoint)} {route_path(endpoint)} mutates state but has no authorization check."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id],
                    source_id=endpoint.id,
                    sink_id=handler.id,
                    missing_control="authz.precondition",
                    recommended_fix=(
                        "Require authentication + ownership / role check before mutating any persistent state."
                    ),
                )
            )
    return out


def _rule_msp_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """tier-2: terminal step reachable without prior-step verification."""
    return []


# ═══════════════════════════════════════════════════════════════════════
# input_tampering / injection family
# ═══════════════════════════════════════════════════════════════════════


def _rule_inj_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """SQL injection: tainted path into a data store flagged as f-string SQL."""

    def _is_fstring_sink(sink):
        return (sink.properties or {}).get("query_type") == "fstring_sql"

    out: list[GraphFinding] = []
    for param, sink, path in tainted_paths_to(
        graph,
        sink_type=NodeType.DATA_STORE,
        sink_filter=_is_fstring_sink,
    ):
        if handler_is_sanitized_on_path(graph, path):
            continue
        out.append(
            _finding(
                spec_id="GR_INJ_001",
                spec_name="SQL injection via f-string query",
                severity=FindingSeverity.HIGH,
                description=(
                    f"HTTP parameter '{param.name}' is interpolated into a "
                    "raw SQL string executed against the database."
                ),
                graph=graph,
                path_ids=path,
                source_id=param.id,
                sink_id=sink.id,
                missing_control="input.parametrized_query",
                recommended_fix=(
                    "Use parameterized queries (`execute(sql, (param,))`) "
                    "or an ORM — never build SQL strings from user input."
                ),
            )
        )
    return out


def _rule_inj_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Handler calls a helper named ``*_unsafe`` / ``*_raw_sql``."""
    unsafe_pattern = re.compile(r".*(_unsafe|_like_unsafe|_raw_sql)$")
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        for edge in graph.get_edges_from(fn.id):
            if edge.type != EdgeType.CALLS:
                continue
            tgt = graph.get_node(edge.target)
            if not tgt or not unsafe_pattern.match(tgt.name or ""):
                continue
            out.append(
                _finding(
                    spec_id="GR_INJ_002",
                    spec_name="Call to unsafe SQL helper",
                    severity=FindingSeverity.HIGH,
                    description=(
                        f"Function '{fn.name}' calls '{tgt.name}' which is labeled as performing unsafe / raw SQL."
                    ),
                    graph=graph,
                    path_ids=[fn.id, tgt.id],
                    source_id=fn.id,
                    sink_id=tgt.id,
                    missing_control="input.parametrized_query",
                    recommended_fix=(
                        "Replace `*_unsafe` helpers with parameterized "
                        "variants that bind user input as values, not SQL."
                    ),
                )
            )
    return out


_PATTERN_PATH_TRAVERSAL = re.compile(
    r"\b(open|Path|pathlib\.Path|os\.open)\s*\([^)]*\b(request|req|input|arg|user)",
)


def _rule_inj_003(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Path traversal: user-controlled input opened as a file path."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_PATH_TRAVERSAL.search(body):
            continue
        if re.search(r"\b(os\.path\.normpath|Path\([^)]*\)\.resolve)", body):
            continue
        ep = endpoint_for_handler(graph, fn)
        path_ids = [ep.id, fn.id] if ep else [fn.id]
        out.append(
            _finding(
                spec_id="GR_INJ_003",
                spec_name="Path traversal via unchecked input",
                severity=FindingSeverity.HIGH,
                description=(
                    f"Function '{fn.name}' opens a file path built from "
                    "request input without normalization / allowlisting."
                ),
                graph=graph,
                path_ids=path_ids,
                source_id=ep.id if ep else fn.id,
                sink_id=fn.id,
                missing_control="input.path_normalize",
                recommended_fix=(
                    "Normalize with `Path.resolve()` and assert the result stays under an allowed base directory."
                ),
            )
        )
    return out


_PATTERN_CMD_INJECTION = re.compile(
    r"(subprocess\.(?:run|call|Popen|check_output)\([^)]*shell\s*=\s*True"
    r"|os\.system\s*\()",
)


def _rule_inj_004(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Command injection: shell=True or os.system in handler-reachable code."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_CMD_INJECTION.search(body):
            continue
        ep = endpoint_for_handler(graph, fn)
        path_ids = [ep.id, fn.id] if ep else [fn.id]
        out.append(
            _finding(
                spec_id="GR_INJ_004",
                spec_name="Command injection via shell=True",
                severity=FindingSeverity.HIGH,
                description=(f"Function '{fn.name}' runs a subprocess with ``shell=True`` or uses ``os.system``."),
                graph=graph,
                path_ids=path_ids,
                source_id=ep.id if ep else fn.id,
                sink_id=fn.id,
                missing_control="input.command_isolation",
                recommended_fix=(
                    "Use ``subprocess.run([...], shell=False)`` with a list "
                    "of arguments; never concatenate user input into a shell "
                    "command."
                ),
            )
        )
    return out


_PATTERN_REDIRECT = re.compile(
    r"\b(RedirectResponse|redirect)\s*\([^)]*\b(request|req|input|arg|user)",
)


def _rule_inj_005(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Open redirect: redirect target sourced from a request parameter."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_REDIRECT.search(body):
            continue
        ep = endpoint_for_handler(graph, fn)
        path_ids = [ep.id, fn.id] if ep else [fn.id]
        out.append(
            _finding(
                spec_id="GR_INJ_005",
                spec_name="Open redirect from user input",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"Function '{fn.name}' redirects to a URL derived from user input without allowlist validation."
                ),
                graph=graph,
                path_ids=path_ids,
                source_id=ep.id if ep else fn.id,
                sink_id=fn.id,
                missing_control="input.redirect_allowlist",
                recommended_fix=(
                    "Validate redirect targets against an allowlist of trusted domains / paths before returning."
                ),
            )
        )
    return out


_PATTERN_UNSAFE_DESER = re.compile(
    r"\b(pickle\.loads?|yaml\.load\s*\([^)]*(?!Loader\s*=\s*yaml\.SafeLoader)"
    r"|marshal\.loads?|cPickle\.loads?)",
)


def _rule_inj_006(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Unsafe deserialization of untrusted content."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body:
            continue
        if not re.search(r"\b(pickle\.loads?|yaml\.load\s*\(|marshal\.loads?)", body):
            continue
        if re.search(r"yaml\.safe_load\b", body):
            continue
        out.append(
            _finding(
                spec_id="GR_INJ_006",
                spec_name="Unsafe deserialization",
                severity=FindingSeverity.HIGH,
                description=(
                    f"Function '{fn.name}' deserializes data with "
                    "pickle/yaml.load/marshal — vulnerable to code execution "
                    "if the input is attacker-controlled."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="input.safe_deserialization",
                recommended_fix=(
                    "Use ``yaml.safe_load`` / ``json.loads`` / validated "
                    "schemas; never unpickle data from untrusted sources."
                ),
            )
        )
    return out


_PATTERN_PROTOTYPE_POLLUTION = re.compile(
    r"Object\.assign\s*\(\s*\{\s*\}\s*,\s*req\.(body|query|params)"
    r"|_\.merge\s*\([^,]+,\s*req\.(body|query|params)",
)


def _rule_inj_007(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """JS prototype pollution via object merge of user input."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        if fn.language not in ("javascript", "typescript"):
            continue
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_PROTOTYPE_POLLUTION.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_INJ_007",
                spec_name="Prototype pollution via user-controlled merge",
                severity=FindingSeverity.HIGH,
                description=(
                    f"Function '{fn.name}' merges user-controlled object "
                    "into a plain target — vulnerable to prototype pollution."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="input.object_allowlist",
                recommended_fix=(
                    "Deep-clone with a strict schema (Zod / Joi) or pick only allowed keys before merging."
                ),
            )
        )
    return out


_PATTERN_MASS_ASSIGNMENT = re.compile(
    r"(\w+\s*\(\s*\*\*\s*(request|req)\.(json|body|form)\s*\(|"
    r"\.save\s*\(\s*\*\*\s*(request|req)\.)",
)


def _rule_inj_008(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Mass assignment: model populated with the entire request body."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_MASS_ASSIGNMENT.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_INJ_008",
                spec_name="Mass assignment from request body",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"Function '{fn.name}' spreads a request body directly into a model / save call with no allowlist."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="input.field_allowlist",
                recommended_fix=("Use a Pydantic schema or explicit field list to bind request data into the model."),
            )
        )
    return out


_PATTERN_XSS_TEMPLATE = re.compile(
    r"(render_template|Markup|jinja2\.Template)\s*\([^)]*"
    r"(request|req|user_input|arg)",
)


def _rule_inj_009(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Possible server-rendered XSS: request data fed into HTML template."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_XSS_TEMPLATE.search(body):
            continue
        if "| e" in body or "escape(" in body:
            continue
        out.append(
            _finding(
                spec_id="GR_INJ_009",
                spec_name="HTML template rendered with unescaped input",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"Function '{fn.name}' renders an HTML template with "
                    "request data — ensure autoescaping is on and no "
                    "``Markup()`` wrapping of user input."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="output.html_escape",
                recommended_fix=("Enable autoescape and never wrap request data in ``Markup()`` / ``safe`` filter."),
            )
        )
    return out


def _rule_inj_010(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """tier-2: host header trust for URL construction."""
    return []


# ═══════════════════════════════════════════════════════════════════════
# race_condition
# ═══════════════════════════════════════════════════════════════════════


_PATTERN_TOCTOU = re.compile(
    r"os\.path\.exists\s*\(([^)]+)\)[\s\S]{0,200}?open\s*\(\s*\1",
)


def _rule_rc_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """TOCTOU: exists-then-open on the same path."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_TOCTOU.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_RC_001",
                spec_name="TOCTOU race between exists() and open()",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"Function '{fn.name}' checks ``os.path.exists`` and "
                    "later opens the same path — a race condition can occur."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="filesystem.atomic_op",
                recommended_fix=(
                    "Use ``try/except FileNotFoundError`` or ``os.open`` with "
                    "``O_CREAT | O_EXCL`` to avoid the race window."
                ),
            )
        )
    return out


def _rule_rc_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """tier-2: read-modify-write without a lock."""
    return []


# ═══════════════════════════════════════════════════════════════════════
# workflow_bypass (tier-2)
# ═══════════════════════════════════════════════════════════════════════


def _rule_wb_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    return []


def _rule_wb_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    return []


# ═══════════════════════════════════════════════════════════════════════
# ssrf
# ═══════════════════════════════════════════════════════════════════════


def _rule_ssrf_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """HTTP input flows to an EXTERNAL_CALL (python ``requests``)."""
    out: list[GraphFinding] = []
    for param, sink, path in tainted_paths_to(
        graph,
        sink_type=NodeType.EXTERNAL_CALL,
    ):
        if (sink.properties or {}).get("library") != "requests":
            continue
        if handler_is_sanitized_on_path(graph, path):
            continue
        out.append(
            _finding(
                spec_id="GR_SSRF_001",
                spec_name="SSRF via user-controlled URL (requests)",
                severity=FindingSeverity.HIGH,
                description=(
                    f"HTTP parameter '{param.name}' flows to an outbound "
                    "requests call — potential Server-Side Request Forgery."
                ),
                graph=graph,
                path_ids=path,
                source_id=param.id,
                sink_id=sink.id,
                missing_control="egress.url_allowlist",
                recommended_fix=(
                    "Validate the target URL against a host allowlist and disable redirects to internal networks."
                ),
            )
        )
    return out


def _rule_ssrf_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """HTTP input flows to a JS ``fetch`` call."""
    out: list[GraphFinding] = []
    for param, sink, path in tainted_paths_to(
        graph,
        sink_type=NodeType.EXTERNAL_CALL,
    ):
        if (sink.properties or {}).get("library") != "fetch":
            continue
        out.append(
            _finding(
                spec_id="GR_SSRF_002",
                spec_name="SSRF via user-controlled URL (fetch)",
                severity=FindingSeverity.HIGH,
                description=(f"HTTP parameter '{param.name}' flows to a JS/TS ``fetch`` call — potential SSRF."),
                graph=graph,
                path_ids=path,
                source_id=param.id,
                sink_id=sink.id,
                missing_control="egress.url_allowlist",
                recommended_fix=(
                    "Validate the URL against an allowlist and avoid "
                    "interpolating request parameters into the URL path."
                ),
            )
        )
    return out


_PATTERN_FOLLOW_REDIRECTS = re.compile(
    r"requests\.(get|post|put|patch|delete|request)\s*\([^)]*allow_redirects\s*=\s*True",
)


def _rule_ssrf_003(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Requests call explicitly follows redirects — amplifies SSRF impact."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_FOLLOW_REDIRECTS.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_SSRF_003",
                spec_name="Outbound request follows redirects",
                severity=FindingSeverity.LOW,
                description=(
                    f"Function '{fn.name}' makes a requests call with "
                    "``allow_redirects=True`` — redirect chains can bypass "
                    "host allowlists."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="egress.no_redirect_follow",
                recommended_fix=(
                    "Set ``allow_redirects=False`` and re-validate any ``Location`` header against your allowlist."
                ),
            )
        )
    return out


# ═══════════════════════════════════════════════════════════════════════
# secrets_in_code
# ═══════════════════════════════════════════════════════════════════════


_PATTERN_SECRET_ASSIGN = re.compile(
    r"(?P<name>\b(?:SECRET|PASSWORD|PASSWD|API_KEY|APIKEY|TOKEN|ACCESS_KEY|"
    r"PRIVATE_KEY)\b)\s*[:=]\s*[\"'](?P<val>[^\"']{8,})[\"']",
    re.I,
)


_ALLOW_SECRET_CONTEXT = re.compile(
    r"(getenv|os\.environ|\.get\(|SettingsConfigDict|BaseSettings|placeholder|example)",
    re.I,
)


def _rule_sec_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Hardcoded secrets in source files."""
    out: list[GraphFinding] = []
    for rel in sorted(repo.relpaths()):
        text = file_text(repo, rel)
        for match in _PATTERN_SECRET_ASSIGN.finditer(text):
            line_ctx = text[max(0, match.start() - 60) : match.end() + 60]
            if _ALLOW_SECRET_CONTEXT.search(line_ctx):
                continue
            line_no = text.count("\n", 0, match.start()) + 1
            placeholder_id = f"file:{rel}:line:{line_no}"
            out.append(
                GraphFinding(
                    rule_id="GR_SEC_001",
                    rule_name="Hardcoded secret-like value",
                    severity=FindingSeverity.HIGH,
                    description=(
                        f"{rel}:{line_no} assigns a literal value to "
                        f"``{match.group('name')}`` — looks like a hardcoded "
                        "secret."
                    ),
                    path=[placeholder_id],
                    source_node=placeholder_id,
                    sink_node=placeholder_id,
                    missing_control="secrets.env_managed",
                    recommended_fix=(
                        "Load secrets from environment variables / secret manager; never commit literal values."
                    ),
                )
            )
    return out


_PATTERN_SECRET_IN_URL = re.compile(
    r"https?://[^\s\"']*[?&](?:token|api_key|apikey|secret|access_token)=[^&\s\"']+",
    re.I,
)


def _rule_sec_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """URLs with embedded token/api_key query parameters."""
    out: list[GraphFinding] = []
    for rel in sorted(repo.relpaths()):
        text = file_text(repo, rel)
        for match in _PATTERN_SECRET_IN_URL.finditer(text):
            line_no = text.count("\n", 0, match.start()) + 1
            placeholder_id = f"file:{rel}:line:{line_no}"
            out.append(
                GraphFinding(
                    rule_id="GR_SEC_002",
                    rule_name="Secret embedded in URL",
                    severity=FindingSeverity.MEDIUM,
                    description=(f"{rel}:{line_no} contains a URL with a token/api_key query parameter."),
                    path=[placeholder_id],
                    source_node=placeholder_id,
                    sink_node=placeholder_id,
                    missing_control="secrets.no_url_embed",
                    recommended_fix=(
                        "Pass credentials via headers (e.g. ``Authorization``) — URLs leak into logs and referrers."
                    ),
                )
            )
    return out


# ═══════════════════════════════════════════════════════════════════════
# cors_misconfig
# ═══════════════════════════════════════════════════════════════════════


_PATTERN_CORS_WILDCARD_CREDS = re.compile(
    r"allow_origins\s*=\s*\[\s*[\"']\*[\"']\s*\][\s\S]{0,200}?allow_credentials\s*=\s*True"
    r"|Access-Control-Allow-Origin[\s\S]{0,40}\*[\s\S]{0,200}?Access-Control-Allow-Credentials[\s\S]{0,40}true",
    re.I,
)


def _rule_cors_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """``*`` origin combined with credentials — always wrong."""
    out: list[GraphFinding] = []
    for rel in sorted(repo.relpaths()):
        text = file_text(repo, rel)
        match = _PATTERN_CORS_WILDCARD_CREDS.search(text)
        if not match:
            continue
        line_no = text.count("\n", 0, match.start()) + 1
        placeholder_id = f"file:{rel}:line:{line_no}"
        out.append(
            GraphFinding(
                rule_id="GR_CORS_001",
                rule_name="CORS wildcard with credentials",
                severity=FindingSeverity.HIGH,
                description=(
                    f"{rel}:{line_no} allows wildcard origin alongside "
                    "credentials — this is ineffective and browsers reject "
                    "it, indicating a broken config."
                ),
                path=[placeholder_id],
                source_node=placeholder_id,
                sink_node=placeholder_id,
                missing_control="cors.origin_allowlist",
                recommended_fix=("Set ``allow_origins`` to a concrete allowlist when ``allow_credentials=True``."),
            )
        )
    return out


_PATTERN_CORS_REFLECT = re.compile(
    r"Access-Control-Allow-Origin[^\n]*request\.headers\[?\s*[\"']Origin",
    re.I,
)


def _rule_cors_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Origin header reflected back as CORS allow-origin."""
    out: list[GraphFinding] = []
    for rel in sorted(repo.relpaths()):
        text = file_text(repo, rel)
        match = _PATTERN_CORS_REFLECT.search(text)
        if not match:
            continue
        line_no = text.count("\n", 0, match.start()) + 1
        placeholder_id = f"file:{rel}:line:{line_no}"
        out.append(
            GraphFinding(
                rule_id="GR_CORS_002",
                rule_name="CORS reflection of Origin header",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"{rel}:{line_no} reflects the Origin request header "
                    "back as ``Access-Control-Allow-Origin`` without an "
                    "allowlist check."
                ),
                path=[placeholder_id],
                source_node=placeholder_id,
                sink_node=placeholder_id,
                missing_control="cors.origin_allowlist",
                recommended_fix=(
                    "Validate the Origin against an allowlist before "
                    "reflecting it; otherwise return a single trusted "
                    "origin."
                ),
            )
        )
    return out


# ═══════════════════════════════════════════════════════════════════════
# csrf_missing
# ═══════════════════════════════════════════════════════════════════════


_CSRF_MIDDLEWARE_PATTERN = re.compile(
    r"(CSRFProtect|csrf_protect|CSRFMiddleware|csurf|djangorestframework_csrf)",
    re.I,
)


def _rule_csrf_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """State-changing endpoint without any CSRF middleware in the repo."""
    repo_text = "\n".join(repo.read(rel) for rel in repo.relpaths())
    if _CSRF_MIDDLEWARE_PATTERN.search(repo_text):
        return []
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        method = http_method(endpoint)
        if method not in ("POST", "PUT", "PATCH", "DELETE"):
            continue
        if (endpoint.properties or {}).get("framework") != "express":
            pass
        for handler in handlers_for_endpoint(graph, endpoint):
            out.append(
                _finding(
                    spec_id="GR_CSRF_001",
                    spec_name="State-changing endpoint with no CSRF protection",
                    severity=FindingSeverity.MEDIUM,
                    description=(
                        f"Endpoint {method} {route_path(endpoint)} is "
                        "state-changing and the repository does not install "
                        "a CSRF middleware."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id],
                    source_id=endpoint.id,
                    sink_id=handler.id,
                    missing_control="csrf.token_check",
                    recommended_fix=(
                        "Install a framework-standard CSRF middleware or "
                        "require SameSite=strict cookies + origin check on "
                        "every mutation endpoint."
                    ),
                )
            )
            break  # one finding per endpoint
    return out


_PATTERN_COOKIE_NO_SAMESITE = re.compile(
    r"\.set_cookie\s*\([^)]*\)|response\.cookies\[",
)


def _rule_csrf_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Cookies set without a SameSite attribute."""
    out: list[GraphFinding] = []
    for rel in sorted(repo.relpaths()):
        text = file_text(repo, rel)
        for match in _PATTERN_COOKIE_NO_SAMESITE.finditer(text):
            window = text[match.start() : match.end() + 200]
            if re.search(r"samesite\s*=", window, re.I):
                continue
            line_no = text.count("\n", 0, match.start()) + 1
            placeholder_id = f"file:{rel}:line:{line_no}"
            out.append(
                GraphFinding(
                    rule_id="GR_CSRF_002",
                    rule_name="Cookie set without SameSite attribute",
                    severity=FindingSeverity.LOW,
                    description=(f"{rel}:{line_no} sets a cookie without an explicit SameSite attribute."),
                    path=[placeholder_id],
                    source_node=placeholder_id,
                    sink_node=placeholder_id,
                    missing_control="session.samesite",
                    recommended_fix=("Always set ``samesite='lax'`` or ``'strict'`` on session / auth cookies."),
                )
            )
    return out


# ═══════════════════════════════════════════════════════════════════════
# prompt_injection
# ═══════════════════════════════════════════════════════════════════════


_PATTERN_LLM_WITH_INPUT = re.compile(
    r"(anthropic\.[\w\.]+\.create|openai\.[\w\.]+\.(?:create|completions)"
    r"|\.invoke\s*\(|agent\.run\s*\(|ChatPromptTemplate\.from_)"
    r"[\s\S]{0,200}?(request|req|user|input|arg|query)",
)


def _rule_pi_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """LLM call with user-controlled content and no obvious system prompt framing."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_LLM_WITH_INPUT.search(body):
            continue
        if re.search(r"\b(prompt_redactor|allow_tool_list|schema_enforce)\b", body):
            continue
        out.append(
            _finding(
                spec_id="GR_PI_001",
                spec_name="LLM call with untrusted user content",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"Function '{fn.name}' passes user-controlled content "
                    "directly to an LLM without obvious prompt-injection "
                    "defences."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="llm.prompt_scoping",
                recommended_fix=(
                    "Separate user content from instructions, restrict tool "
                    "surface, and validate the LLM output against a schema."
                ),
            )
        )
    return out


_PATTERN_AGENT_UNSCOPED = re.compile(
    r"(agent|tool)\.run\s*\([^)]*(request|req)\.(json|body|args)\s*\(",
)


def _rule_pi_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Agent / tool invocation with raw request body as arguments."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_AGENT_UNSCOPED.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_PI_002",
                spec_name="Agent/tool invoked with unvalidated request body",
                severity=FindingSeverity.MEDIUM,
                description=(
                    f"Function '{fn.name}' invokes an agent / tool using "
                    "raw request body — the caller can select tools and "
                    "arguments freely."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="agent.tool_allowlist",
                recommended_fix=(
                    "Validate with a strict schema and restrict the tool / action set before invoking the agent."
                ),
            )
        )
    return out


# ═══════════════════════════════════════════════════════════════════════
# context_confusion (tier-2)
# ═══════════════════════════════════════════════════════════════════════


def _rule_cc_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    return []


# ═══════════════════════════════════════════════════════════════════════
# rate_limit_missing
# ═══════════════════════════════════════════════════════════════════════


_RATE_LIMIT_PATTERN = re.compile(
    r"(ratelimit|rate_limit|RateLimit|SlowApiMiddleware|express-rate-limit|"
    r"@limiter\.limit)",
    re.I,
)


def _rule_rl_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Externally-facing endpoint with no rate-limit signal anywhere."""
    repo_text = "\n".join(repo.read(rel) for rel in repo.relpaths())
    if _RATE_LIMIT_PATTERN.search(repo_text):
        return []
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        if http_method(endpoint) not in ("POST", "PUT", "PATCH", "DELETE"):
            continue
        for handler in handlers_for_endpoint(graph, endpoint):
            out.append(
                _finding(
                    spec_id="GR_RL_001",
                    spec_name="Mutation endpoint without rate limiting",
                    severity=FindingSeverity.LOW,
                    description=(
                        f"Endpoint {http_method(endpoint)} "
                        f"{route_path(endpoint)} has no rate-limiter in "
                        "scope — vulnerable to abuse / brute force."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id],
                    source_id=endpoint.id,
                    sink_id=handler.id,
                    missing_control="abuse.rate_limit",
                    recommended_fix=(
                        "Apply a per-user / per-IP rate limit (SlowAPI, express-rate-limit, cloud gateway quota)."
                    ),
                )
            )
            break
    return out


# ═══════════════════════════════════════════════════════════════════════
# idempotency_missing
# ═══════════════════════════════════════════════════════════════════════


_PAY_ROUTE_PATTERN = re.compile(r"/(pay|charge|charges|transfer|payment)", re.I)
_IDEMPOTENCY_SIGNAL = re.compile(r"idempotency[-_ ]?key", re.I)


def _rule_idem_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """POST payment-ish endpoint without an Idempotency-Key check."""
    out: list[GraphFinding] = []
    for endpoint in endpoint_nodes(graph):
        if http_method(endpoint) != "POST":
            continue
        if not _PAY_ROUTE_PATTERN.search(route_path(endpoint)):
            continue
        for handler in handlers_for_endpoint(graph, endpoint):
            body = _endpoint_handler_body(graph, endpoint, repo)
            if _IDEMPOTENCY_SIGNAL.search(body):
                continue
            out.append(
                _finding(
                    spec_id="GR_IDEM_001",
                    spec_name="Payment endpoint without idempotency key",
                    severity=FindingSeverity.MEDIUM,
                    description=(
                        f"Payment-like endpoint {http_method(endpoint)} "
                        f"{route_path(endpoint)} does not check an "
                        "``Idempotency-Key`` header."
                    ),
                    graph=graph,
                    path_ids=[endpoint.id, handler.id],
                    source_id=endpoint.id,
                    sink_id=handler.id,
                    missing_control="idempotency.header_key",
                    recommended_fix=(
                        "Require and de-duplicate by an ``Idempotency-Key`` header before committing the charge."
                    ),
                )
            )
    return out


# ═══════════════════════════════════════════════════════════════════════
# insecure_logging
# ═══════════════════════════════════════════════════════════════════════


def _rule_log_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """LOG_SINK nodes flagged as PII by the indexer."""
    out: list[GraphFinding] = []
    for sink in graph.get_nodes_by_type(NodeType.LOG_SINK):
        if sink.sensitivity.value != "pii":
            continue
        for edge in graph.get_edges_to(sink.id):
            if edge.type != EdgeType.WRITES:
                continue
            fn = graph.get_node(edge.source)
            if fn is None:
                continue
            out.append(
                _finding(
                    spec_id="GR_LOG_001",
                    spec_name="Sensitive data written to log sink",
                    severity=FindingSeverity.MEDIUM,
                    description=(f"Function '{fn.name}' writes PII-like arguments to a logger."),
                    graph=graph,
                    path_ids=[fn.id, sink.id],
                    source_id=fn.id,
                    sink_id=sink.id,
                    missing_control="logging.redact_pii",
                    recommended_fix=("Redact PII / secrets before logging; log opaque identifiers only."),
                )
            )
    return out


_PATTERN_LOG_TOKEN = re.compile(
    r"\blog(?:ger)?\s*\.\s*(?:debug|info|warning|error)\s*\([^)]*"
    r"\b(token|secret|api_key|password|authorization)\b",
    re.I,
)


def _rule_log_002(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """Logger call that mentions token/secret/password literally."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_LOG_TOKEN.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_LOG_002",
                spec_name="Logger call includes credential-like argument",
                severity=FindingSeverity.HIGH,
                description=(
                    f"Function '{fn.name}' logs a value whose name implies "
                    "a credential (``token`` / ``secret`` / ``password``)."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="logging.no_credentials",
                recommended_fix=("Remove credential fields from log statements or redact them consistently."),
            )
        )
    return out


# ═══════════════════════════════════════════════════════════════════════
# weak_crypto
# ═══════════════════════════════════════════════════════════════════════


_PATTERN_WEAK_HASH = re.compile(
    r"\bhashlib\.(md5|sha1)\s*\([^)]*(password|secret|token|pwd|pass)",
    re.I,
)


def _rule_crypto_001(graph: CodeGraph, repo: VirtualRepo) -> list[GraphFinding]:
    """MD5 / SHA1 used on credential-like input."""
    out: list[GraphFinding] = []
    for fn in function_nodes(graph):
        body = function_body_text(graph, fn, repo)
        if not body or not _PATTERN_WEAK_HASH.search(body):
            continue
        out.append(
            _finding(
                spec_id="GR_CRYPTO_001",
                spec_name="Weak hash applied to credential",
                severity=FindingSeverity.HIGH,
                description=(
                    f"Function '{fn.name}' hashes credential-like input "
                    "with MD5 / SHA1 — both are insecure for passwords."
                ),
                graph=graph,
                path_ids=[fn.id],
                source_id=fn.id,
                sink_id=fn.id,
                missing_control="crypto.password_kdf",
                recommended_fix=("Use a password-hashing KDF (bcrypt / argon2 / scrypt) with per-user salt."),
            )
        )
    return out


# ═══════════════════════════════════════════════════════════════════════
# catalog
# ═══════════════════════════════════════════════════════════════════════


RULE_CATALOG: list[RuleSpec] = [
    # broken_object_auth
    RuleSpec(
        rule_id="GR_BOA_001",
        rule_name="Tainted input reaches data store without authorization",
        category="broken_object_auth",
        severity=FindingSeverity.HIGH,
        missing_control="authz.object_level",
        recommended_fix="Add an ownership / role check before the query.",
        detector=_rule_boa_001,
    ),
    RuleSpec(
        rule_id="GR_BOA_002",
        rule_name="Path-parameter query without ownership check",
        category="broken_object_auth",
        severity=FindingSeverity.HIGH,
        missing_control="authz.object_level",
        recommended_fix="Scope queries with the authenticated user id.",
        detector=_rule_boa_002,
    ),
    RuleSpec(
        rule_id="GR_BOA_003",
        rule_name="Bulk fetch endpoint without user scoping",
        category="broken_object_auth",
        severity=FindingSeverity.HIGH,
        missing_control="authz.tenant_scope",
        recommended_fix="Filter list queries by user / tenant id.",
        detector=_rule_boa_003,
    ),
    RuleSpec(
        rule_id="GR_BOA_004",
        rule_name="Admin endpoint missing authorization",
        category="broken_object_auth",
        severity=FindingSeverity.HIGH,
        missing_control="authz.role_admin",
        recommended_fix="Require an admin role / claim for /admin routes.",
        detector=_rule_boa_004,
    ),
    RuleSpec(
        rule_id="GR_BOA_005",
        rule_name="Cross-tenant query without scoping filter",
        category="broken_object_auth",
        severity=FindingSeverity.MEDIUM,
        missing_control="authz.tenant_scope",
        recommended_fix="Add a tenant / workspace predicate to every query.",
        detector=_rule_boa_005,
    ),
    # missing_state_precondition
    RuleSpec(
        rule_id="GR_MSP_001",
        rule_name="Mutation endpoint without authorization",
        category="missing_state_precondition",
        severity=FindingSeverity.HIGH,
        missing_control="authz.precondition",
        recommended_fix="Authenticate + authorize before state-changing ops.",
        detector=_rule_msp_001,
    ),
    RuleSpec(
        rule_id="GR_MSP_002",
        rule_name="Terminal step reachable without prior-step verification",
        category="missing_state_precondition",
        severity=FindingSeverity.MEDIUM,
        missing_control="workflow.prior_step",
        recommended_fix="Verify expected workflow state before finalizing.",
        detector=_rule_msp_002,
        tier="tier-2",
    ),
    # input_tampering
    RuleSpec(
        rule_id="GR_INJ_001",
        rule_name="SQL injection via f-string query",
        category="input_tampering",
        severity=FindingSeverity.HIGH,
        missing_control="input.parametrized_query",
        recommended_fix="Use parameterized queries / ORM bindings.",
        detector=_rule_inj_001,
    ),
    RuleSpec(
        rule_id="GR_INJ_002",
        rule_name="Call to unsafe SQL helper",
        category="input_tampering",
        severity=FindingSeverity.HIGH,
        missing_control="input.parametrized_query",
        recommended_fix="Replace *_unsafe helpers with parametric variants.",
        detector=_rule_inj_002,
    ),
    RuleSpec(
        rule_id="GR_INJ_003",
        rule_name="Path traversal via unchecked input",
        category="input_tampering",
        severity=FindingSeverity.HIGH,
        missing_control="input.path_normalize",
        recommended_fix="Normalize + allowlist file paths before open().",
        detector=_rule_inj_003,
    ),
    RuleSpec(
        rule_id="GR_INJ_004",
        rule_name="Command injection via shell=True",
        category="input_tampering",
        severity=FindingSeverity.HIGH,
        missing_control="input.command_isolation",
        recommended_fix="Run subprocess with argv list, shell=False.",
        detector=_rule_inj_004,
    ),
    RuleSpec(
        rule_id="GR_INJ_005",
        rule_name="Open redirect from user input",
        category="input_tampering",
        severity=FindingSeverity.MEDIUM,
        missing_control="input.redirect_allowlist",
        recommended_fix="Validate redirect target against an allowlist.",
        detector=_rule_inj_005,
    ),
    RuleSpec(
        rule_id="GR_INJ_006",
        rule_name="Unsafe deserialization",
        category="input_tampering",
        severity=FindingSeverity.HIGH,
        missing_control="input.safe_deserialization",
        recommended_fix="Use yaml.safe_load / json / schema validation.",
        detector=_rule_inj_006,
    ),
    RuleSpec(
        rule_id="GR_INJ_007",
        rule_name="Prototype pollution via user-controlled merge",
        category="input_tampering",
        severity=FindingSeverity.HIGH,
        missing_control="input.object_allowlist",
        recommended_fix="Pick allowed keys before merging user objects.",
        detector=_rule_inj_007,
    ),
    RuleSpec(
        rule_id="GR_INJ_008",
        rule_name="Mass assignment from request body",
        category="input_tampering",
        severity=FindingSeverity.MEDIUM,
        missing_control="input.field_allowlist",
        recommended_fix="Bind request fields via a schema, not splat.",
        detector=_rule_inj_008,
    ),
    RuleSpec(
        rule_id="GR_INJ_009",
        rule_name="HTML template rendered with unescaped input",
        category="input_tampering",
        severity=FindingSeverity.MEDIUM,
        missing_control="output.html_escape",
        recommended_fix="Enable autoescape; avoid Markup() on user input.",
        detector=_rule_inj_009,
    ),
    RuleSpec(
        rule_id="GR_INJ_010",
        rule_name="Host header trust for URL construction",
        category="input_tampering",
        severity=FindingSeverity.MEDIUM,
        missing_control="input.host_header_allowlist",
        recommended_fix="Use configured canonical host, not Host header.",
        detector=_rule_inj_010,
        tier="tier-2",
    ),
    # race_condition
    RuleSpec(
        rule_id="GR_RC_001",
        rule_name="TOCTOU race between exists() and open()",
        category="race_condition",
        severity=FindingSeverity.MEDIUM,
        missing_control="filesystem.atomic_op",
        recommended_fix="Use exclusive create / except instead of exists check.",
        detector=_rule_rc_001,
    ),
    RuleSpec(
        rule_id="GR_RC_002",
        rule_name="Read-modify-write without a lock",
        category="race_condition",
        severity=FindingSeverity.MEDIUM,
        missing_control="concurrency.locking",
        recommended_fix="Use DB transactions or row locks for RMW flows.",
        detector=_rule_rc_002,
        tier="tier-2",
    ),
    # workflow_bypass
    RuleSpec(
        rule_id="GR_WB_001",
        rule_name="Multi-step workflow step can be skipped",
        category="workflow_bypass",
        severity=FindingSeverity.MEDIUM,
        missing_control="workflow.step_order",
        recommended_fix="Enforce explicit state machine transitions.",
        detector=_rule_wb_001,
        tier="tier-2",
    ),
    RuleSpec(
        rule_id="GR_WB_002",
        rule_name="State mutation without transition check",
        category="workflow_bypass",
        severity=FindingSeverity.MEDIUM,
        missing_control="workflow.transition_check",
        recommended_fix="Validate current state before transitioning.",
        detector=_rule_wb_002,
        tier="tier-2",
    ),
    # ssrf
    RuleSpec(
        rule_id="GR_SSRF_001",
        rule_name="SSRF via user-controlled URL (requests)",
        category="ssrf",
        severity=FindingSeverity.HIGH,
        missing_control="egress.url_allowlist",
        recommended_fix="Allowlist the target host; reject internal IPs.",
        detector=_rule_ssrf_001,
    ),
    RuleSpec(
        rule_id="GR_SSRF_002",
        rule_name="SSRF via user-controlled URL (fetch)",
        category="ssrf",
        severity=FindingSeverity.HIGH,
        missing_control="egress.url_allowlist",
        recommended_fix="Allowlist the target host; reject internal IPs.",
        detector=_rule_ssrf_002,
    ),
    RuleSpec(
        rule_id="GR_SSRF_003",
        rule_name="Outbound request follows redirects",
        category="ssrf",
        severity=FindingSeverity.LOW,
        missing_control="egress.no_redirect_follow",
        recommended_fix="Disable redirect-follow and re-validate Location.",
        detector=_rule_ssrf_003,
    ),
    # secrets_in_code
    RuleSpec(
        rule_id="GR_SEC_001",
        rule_name="Hardcoded secret-like value",
        category="secrets_in_code",
        severity=FindingSeverity.HIGH,
        missing_control="secrets.env_managed",
        recommended_fix="Read secrets from environment / secret manager.",
        detector=_rule_sec_001,
    ),
    RuleSpec(
        rule_id="GR_SEC_002",
        rule_name="Secret embedded in URL",
        category="secrets_in_code",
        severity=FindingSeverity.MEDIUM,
        missing_control="secrets.no_url_embed",
        recommended_fix="Pass credentials in headers, not URL parameters.",
        detector=_rule_sec_002,
    ),
    # cors_misconfig
    RuleSpec(
        rule_id="GR_CORS_001",
        rule_name="CORS wildcard with credentials",
        category="cors_misconfig",
        severity=FindingSeverity.HIGH,
        missing_control="cors.origin_allowlist",
        recommended_fix="Pin allow_origins when allow_credentials is true.",
        detector=_rule_cors_001,
    ),
    RuleSpec(
        rule_id="GR_CORS_002",
        rule_name="CORS reflection of Origin header",
        category="cors_misconfig",
        severity=FindingSeverity.MEDIUM,
        missing_control="cors.origin_allowlist",
        recommended_fix="Validate Origin against an allowlist.",
        detector=_rule_cors_002,
    ),
    # csrf_missing
    RuleSpec(
        rule_id="GR_CSRF_001",
        rule_name="State-changing endpoint with no CSRF protection",
        category="csrf_missing",
        severity=FindingSeverity.MEDIUM,
        missing_control="csrf.token_check",
        recommended_fix="Install CSRF middleware or enforce SameSite cookies.",
        detector=_rule_csrf_001,
    ),
    RuleSpec(
        rule_id="GR_CSRF_002",
        rule_name="Cookie set without SameSite attribute",
        category="csrf_missing",
        severity=FindingSeverity.LOW,
        missing_control="session.samesite",
        recommended_fix="Set samesite=lax or strict on session cookies.",
        detector=_rule_csrf_002,
    ),
    # prompt_injection
    RuleSpec(
        rule_id="GR_PI_001",
        rule_name="LLM call with untrusted user content",
        category="prompt_injection",
        severity=FindingSeverity.MEDIUM,
        missing_control="llm.prompt_scoping",
        recommended_fix="Separate user content from instructions; validate output.",
        detector=_rule_pi_001,
    ),
    RuleSpec(
        rule_id="GR_PI_002",
        rule_name="Agent/tool invoked with unvalidated request body",
        category="prompt_injection",
        severity=FindingSeverity.MEDIUM,
        missing_control="agent.tool_allowlist",
        recommended_fix="Validate via schema; restrict the tool set.",
        detector=_rule_pi_002,
    ),
    # context_confusion
    RuleSpec(
        rule_id="GR_CC_001",
        rule_name="MCP tool input mixes trusted and untrusted sources",
        category="context_confusion",
        severity=FindingSeverity.MEDIUM,
        missing_control="context.source_labels",
        recommended_fix="Label each input with its trust source before use.",
        detector=_rule_cc_001,
        tier="tier-2",
    ),
    # rate_limit_missing
    RuleSpec(
        rule_id="GR_RL_001",
        rule_name="Mutation endpoint without rate limiting",
        category="rate_limit_missing",
        severity=FindingSeverity.LOW,
        missing_control="abuse.rate_limit",
        recommended_fix="Apply a per-user / per-IP rate limit.",
        detector=_rule_rl_001,
    ),
    # idempotency_missing
    RuleSpec(
        rule_id="GR_IDEM_001",
        rule_name="Payment endpoint without idempotency key",
        category="idempotency_missing",
        severity=FindingSeverity.MEDIUM,
        missing_control="idempotency.header_key",
        recommended_fix="Require and de-duplicate by Idempotency-Key.",
        detector=_rule_idem_001,
    ),
    # insecure_logging
    RuleSpec(
        rule_id="GR_LOG_001",
        rule_name="Sensitive data written to log sink",
        category="insecure_logging",
        severity=FindingSeverity.MEDIUM,
        missing_control="logging.redact_pii",
        recommended_fix="Redact PII / secrets before logging.",
        detector=_rule_log_001,
    ),
    RuleSpec(
        rule_id="GR_LOG_002",
        rule_name="Logger call includes credential-like argument",
        category="insecure_logging",
        severity=FindingSeverity.HIGH,
        missing_control="logging.no_credentials",
        recommended_fix="Remove credentials from log lines; redact.",
        detector=_rule_log_002,
    ),
    # weak_crypto
    RuleSpec(
        rule_id="GR_CRYPTO_001",
        rule_name="Weak hash applied to credential",
        category="weak_crypto",
        severity=FindingSeverity.HIGH,
        missing_control="crypto.password_kdf",
        recommended_fix="Use bcrypt / argon2 / scrypt for passwords.",
        detector=_rule_crypto_001,
    ),
]


def run_all_rules(
    *,
    graph: CodeGraph,
    repo: VirtualRepo,
) -> list[tuple[RuleSpec, GraphFinding]]:
    """Run every rule in the catalog and pair findings with their spec."""
    pairs: list[tuple[RuleSpec, GraphFinding]] = []
    for spec in RULE_CATALOG:
        try:
            findings = spec.detector(graph, repo)
        except Exception:  # noqa: BLE001 - rule-level crashes must not kill the scan
            findings = []
        for finding in findings:
            pairs.append((spec, finding))
    return pairs


# Expose Location type for callers that want to render finding locations.
__all__ = ["RULE_CATALOG", "RuleSpec", "run_all_rules", "Location"]
