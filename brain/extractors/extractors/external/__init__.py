"""External feed extractors (12 sources, ADR-012).

Each subpackage is `extractors.external.<source>` with `.extractor` (Polling
subclass) and `.tasks` (Celery wrappers) modules. All emit atoms to the
SYSTEM_ORG_ID = 0 namespace; linkers project them per-tenant via
DETECTED_IN edges.
"""

SYSTEM_ORG_ID = 0
