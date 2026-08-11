"""Graph schema for ``secure_graph_review``.

This is a trimmed port of ``ct-mcp-latest/src/graph/schema.py`` adapted to the
platform conventions:

- No filesystem / hash metadata is required to construct nodes; ``content_hash``
  has been dropped from the public surface (the platform does not persist
  per-file blobs the way the experimental tree did).
- ``CodeGraph`` remains a Pydantic model so nodes and edges round-trip through
  tests and snapshot fixtures unchanged.
- All node / edge types are kept so detection rules ported from the experiment
  work without further translation.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = "2"


class NodeType(str, Enum):
    MODULE = "module"
    ENDPOINT = "endpoint"
    FUNCTION = "function"
    PARAMETER = "parameter"
    DATA_STORE = "data_store"
    AUTH_CHECK = "auth_check"
    DATA_FIELD = "data_field"
    EXTERNAL_CALL = "external_call"
    SANITIZER = "sanitizer"
    LOG_SINK = "log_sink"
    CONFIG_SECRET = "config_secret"
    FINDING = "finding"
    CONSTRAINT = "constraint"


class TrustZone(str, Enum):
    EXTERNAL = "external"
    INTERNAL = "internal"
    DATA_LAYER = "data_layer"


class SensitivityLevel(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    PII = "pii"
    SECRET = "secret"


class EdgeType(str, Enum):
    CALLS = "calls"
    RECEIVES_INPUT = "receives_input"
    QUERIES = "queries"
    RETURNS_DATA = "returns_data"
    VALIDATES = "validates"
    FLOWS_TO = "flows_to"
    SANITIZES = "sanitizes"
    GUARDS = "guards"
    EXTERNAL_REQUEST = "external_request"
    WRITES = "writes"
    READS = "reads"
    IMPORTS = "imports"
    CONTAINS = "contains"
    DEFINES = "defines"
    FINDING_ON = "finding_on"
    DERIVED_FROM = "derived_from"


class GraphNode(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str
    type: NodeType
    name: str
    trust_zone: TrustZone = TrustZone.INTERNAL
    sensitivity: SensitivityLevel = SensitivityLevel.PUBLIC
    file_path: str | None = None
    line_number: int | None = None
    properties: dict[str, str] = {}

    qualified_name: str | None = None
    language: str | None = None
    start_line: int | None = None
    end_line: int | None = None


class GraphEdge(BaseModel):
    model_config = ConfigDict(extra="allow")

    source: str
    target: str
    type: EdgeType
    properties: dict[str, str] = {}
    confidence: float = 1.0
    source_analysis: str = "rule"


class FileBlob(BaseModel):
    model_config = ConfigDict(extra="allow")

    path: str
    language: str | None = None
    parse_status: str = "ok"


class CodeGraph(BaseModel):
    """A directed graph of code structure, data flows and trust boundaries."""

    model_config = ConfigDict(extra="allow")

    schema_version: str = SCHEMA_VERSION
    repo_id: str | None = None
    file: FileBlob | None = None
    nodes: list[GraphNode] = []
    edges: list[GraphEdge] = []

    def get_node(self, node_id: str) -> GraphNode | None:
        for node in self.nodes:
            if node.id == node_id:
                return node
        return None

    def get_edges_from(self, node_id: str) -> list[GraphEdge]:
        return [edge for edge in self.edges if edge.source == node_id]

    def get_edges_to(self, node_id: str) -> list[GraphEdge]:
        return [edge for edge in self.edges if edge.target == node_id]

    def get_nodes_by_type(self, node_type: NodeType) -> list[GraphNode]:
        return [node for node in self.nodes if node.type == node_type]

    def find_paths(
        self,
        start_id: str,
        end_id: str,
        max_depth: int = 10,
    ) -> list[list[str]]:
        paths: list[list[str]] = []
        queue: list[list[str]] = [[start_id]]
        while queue:
            current_path = queue.pop(0)
            current_node = current_path[-1]
            if len(current_path) > max_depth:
                continue
            if current_node == end_id and len(current_path) > 1:
                paths.append(current_path)
                continue
            for edge in self.get_edges_from(current_node):
                if edge.target not in current_path:
                    queue.append(current_path + [edge.target])
        return paths

    def has_node_of_type_in_path(self, path: list[str], node_type: NodeType) -> bool:
        for node_id in path[1:-1]:
            node = self.get_node(node_id)
            if node and node.type == node_type:
                return True
        return False

    def has_any_node_of_types_in_path(
        self,
        path: list[str],
        node_types: list[NodeType],
    ) -> bool:
        for node_id in path[1:-1]:
            node = self.get_node(node_id)
            if node and node.type in node_types:
                return True
        return False

    def one_hop_subgraph(self, node_ids: list[str]) -> "CodeGraph":
        core = set(node_ids)
        keep: set[str] = set(core)
        for edge in self.edges:
            if edge.source in core:
                keep.add(edge.target)
            if edge.target in core:
                keep.add(edge.source)
        return CodeGraph(
            schema_version=self.schema_version,
            repo_id=self.repo_id,
            file=None,
            nodes=[node for node in self.nodes if node.id in keep],
            edges=[edge for edge in self.edges if edge.source in keep and edge.target in keep],
        )


class FindingSeverity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class GraphFinding(BaseModel):
    """A raw finding produced by a deterministic detector rule."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str
    rule_name: str
    severity: FindingSeverity
    description: str
    path: list[str]
    source_node: str
    sink_node: str
    missing_control: str
    recommended_fix: str


class VerifierVerdict(str, Enum):
    TRUE_POSITIVE = "true_positive"
    FALSE_POSITIVE = "false_positive"
    UNCERTAIN = "uncertain"


class VerifiedFinding(BaseModel):
    """A graph finding plus its LLM-verified verdict and rationale."""

    model_config = ConfigDict(extra="forbid")

    finding: GraphFinding
    verdict: VerifierVerdict
    confidence: float = Field(ge=0.0, le=1.0)
    reasoning: str
    evidence_nodes: list[str] = []
    missing_context: list[str] = []
    suggested_fix: str = ""
    model: str = ""
    prompt_version: str = ""
    cached: bool = False
    error: str | None = None
