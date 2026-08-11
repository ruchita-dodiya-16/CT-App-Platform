"""Real-data demo integration toolkit.

Modules in this package intentionally default to explicit dry-run support so
demo operators can inspect planned external writes before using real tokens.
"""

from demo_seed.realdata.utils import ActionResult, PluginAssignment, PushResult, mask_secrets

__all__ = ["ActionResult", "PluginAssignment", "PushResult", "mask_secrets"]
