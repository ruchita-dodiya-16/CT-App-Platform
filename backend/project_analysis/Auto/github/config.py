"""GitHub client configuration with safe defaults."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GitHubClientConfig:
    """Tuning knobs for ``GitHubClient``. All values have safe production defaults."""

    api_base_url: str = "https://api.github.com"
    timeout_seconds: float = 30.0
    max_retries: int = 3
    base_delay_seconds: float = 1.0
    max_delay_seconds: float = 30.0
