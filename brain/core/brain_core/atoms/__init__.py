"""Pydantic v2 atom schemas. Subclass `BaseAtom` for every new atom type."""

from brain_core.atoms.agent import AgentAtom, AgentPayload
from brain_core.atoms.base import BaseAtom
from brain_core.atoms.change import ChangeAtom, ChangePayload, ReadinessComponents
from brain_core.atoms.code import (
    ArchitectureRuleAtom,
    ArchitectureRulePayload,
    CodeAtom,
    CodePayload,
    DataStoreAtom,
    DataStorePayload,
    DependencyAtom,
    DependencyPayload,
    FunctionAtom,
    FunctionPayload,
    ImportAtom,
    ImportPayload,
    RepoAtom,
    RepoPayload,
    ServiceAtom,
    ServicePayload,
    TrustBoundaryAtom,
    TrustBoundaryPayload,
)
from brain_core.atoms.decision import (
    DecisionAtom,
    DecisionPayload,
    MergeAtom,
    MergePayload,
    ReviewAtom,
    ReviewPayload,
)
from brain_core.atoms.external import ExternalIntelAtom, ExternalIntelPayload
from brain_core.atoms.feedback import FeedbackAtom, FeedbackPayload
from brain_core.atoms.governance import GovernanceTraceAtom, GovernanceTracePayload
from brain_core.atoms.intent import (
    DiscussionAtom,
    DiscussionPayload,
    IDEPromptAtom,
    IDEPromptPayload,
    IncidentAtom,
    IncidentPayload,
    IntentAtom,
    IntentPayload,
)
from brain_core.atoms.person import PersonAtom, PersonPayload, TeamAtom, TeamPayload
from brain_core.atoms.policy import (
    ComplianceFrameworkAtom,
    ComplianceFrameworkPayload,
    PolicyAtom,
    PolicyPayload,
)
from brain_core.atoms.provenance import (
    ComplianceEvidenceAtom,
    ComplianceEvidencePayload,
    ProvenanceAtom,
    ProvenancePayload,
)
from brain_core.atoms.threat import (
    AdversarialAIAtom,
    AdversarialAIPayload,
    AttackPatternAtom,
    AttackPatternPayload,
    CWEAtom,
    CWEPayload,
    DefensiveTechniqueAtom,
    DefensiveTechniquePayload,
    ExploitabilityAtom,
    ExploitabilityPayload,
    KnownExploitedAtom,
    KnownExploitedPayload,
    MitreTechniqueAtom,
    MitreTechniquePayload,
    ThreatAtom,
    ThreatPayload,
)
from brain_core.atoms.types import AtomType
from brain_core.atoms.verify import VerificationAtom, VerificationPayload, VerifyReason

__all__ = [
    # threat universe
    "AdversarialAIAtom",
    "AdversarialAIPayload",
    # agent
    "AgentAtom",
    "AgentPayload",
    # architecture rules
    "ArchitectureRuleAtom",
    "ArchitectureRulePayload",
    # base
    "AtomType",
    "AttackPatternAtom",
    "AttackPatternPayload",
    "BaseAtom",
    "CWEAtom",
    "CWEPayload",
    # change
    "ChangeAtom",
    "ChangePayload",
    # code
    "CodeAtom",
    "CodePayload",
    # compliance evidence
    "ComplianceEvidenceAtom",
    "ComplianceEvidencePayload",
    # policy
    "ComplianceFrameworkAtom",
    "ComplianceFrameworkPayload",
    "DataStoreAtom",
    "DataStorePayload",
    # decision
    "DecisionAtom",
    "DecisionPayload",
    "DefensiveTechniqueAtom",
    "DefensiveTechniquePayload",
    "DependencyAtom",
    "DependencyPayload",
    # intent / discussion / incident / ide-prompt
    "DiscussionAtom",
    "DiscussionPayload",
    "ExploitabilityAtom",
    "ExploitabilityPayload",
    # external
    "ExternalIntelAtom",
    "ExternalIntelPayload",
    # feedback
    "FeedbackAtom",
    "FeedbackPayload",
    "FunctionAtom",
    "FunctionPayload",
    # governance
    "GovernanceTraceAtom",
    "GovernanceTracePayload",
    "IDEPromptAtom",
    "IDEPromptPayload",
    "ImportAtom",
    "ImportPayload",
    "IncidentAtom",
    "IncidentPayload",
    "IntentAtom",
    "IntentPayload",
    "KnownExploitedAtom",
    "KnownExploitedPayload",
    "MergeAtom",
    "MergePayload",
    "MitreTechniqueAtom",
    "MitreTechniquePayload",
    # person
    "PersonAtom",
    "PersonPayload",
    "PolicyAtom",
    "PolicyPayload",
    # provenance
    "ProvenanceAtom",
    "ProvenancePayload",
    "ReadinessComponents",
    "RepoAtom",
    "RepoPayload",
    "ReviewAtom",
    "ReviewPayload",
    "ServiceAtom",
    "ServicePayload",
    "TeamAtom",
    "TeamPayload",
    "ThreatAtom",
    "ThreatPayload",
    "TrustBoundaryAtom",
    "TrustBoundaryPayload",
    # verify
    "VerificationAtom",
    "VerificationPayload",
    "VerifyReason",
]
