"""E2E fake service implementations — deterministic, no network."""

from .fake_ci import FakeCIProvider
from .fake_github import FakeGitHubClient
from .fake_llm import make_fake_llm_gateway
from .fake_slack import CapturingChatPlugin
from .fake_vfs import FakeVFSContext

__all__ = [
    "FakeGitHubClient",
    "FakeVFSContext",
    "CapturingChatPlugin",
    "make_fake_llm_gateway",
    "FakeCIProvider",
]
