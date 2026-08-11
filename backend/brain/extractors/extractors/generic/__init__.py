"""Generic connector framework (ADR-011).

YAML-driven extractor for net-new external sources. Customers (or admins) upload
a YAML config that describes the source (HTTP URL or webhook), JSONPath field
mapping, and atom type. The system validates against `connector.schema.json`,
runs in staging-topic dry-run, and then promotes to live once the user confirms.
"""
