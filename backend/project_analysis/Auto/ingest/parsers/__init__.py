"""Scanner-specific parsers for the ingest layer."""

from project_analysis.Auto.ingest.parsers.osv_parser import OsvParser
from project_analysis.Auto.ingest.parsers.sarif_parser import SarifParser
from project_analysis.Auto.ingest.parsers.threat_model_parser import ThreatModelParser

__all__ = ["OsvParser", "SarifParser", "ThreatModelParser"]
