"""Typed error hierarchy for AutoFix GitHub operations."""

from __future__ import annotations


class GitHubAutoFixError(Exception):
    """Base error for all AutoFix GitHub operations."""

    retryable: bool = False
    http_status: int | None = None

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = False,
        http_status: int | None = None,
        operation: str = "",
    ) -> None:
        self.retryable = retryable
        self.http_status = http_status
        self.operation = operation
        super().__init__(message)

    @property
    def public_message(self) -> str:
        return str(self)


class GitHubCredentialUnavailableError(GitHubAutoFixError):
    """Platform GitHub credentials could not be retrieved for this org/project."""

    def __init__(self, org_id: int | None = None, *, detail: str = "") -> None:
        extra = f" (org_id={org_id})" if org_id is not None else ""
        msg = (
            f"GitHub credentials are unavailable{extra}. "
            "Please ensure the GitHub App is installed and connected from Settings > Integrations."
        )
        if detail:
            msg += f" Detail: {detail}"
        super().__init__(msg, retryable=False, operation="get_credentials")


class GitHubCredentialExpiredError(GitHubAutoFixError):
    """Installation token expired or could not be refreshed."""

    def __init__(self, org_id: int | None = None) -> None:
        extra = f" (org_id={org_id})" if org_id is not None else ""
        super().__init__(
            f"GitHub credentials have expired{extra}. "
            "The platform will attempt to refresh automatically on the next request.",
            retryable=True,
            operation="get_credentials",
        )


class GitHubCredentialRevokedError(GitHubAutoFixError):
    """GitHub App installation was removed or suspended."""

    def __init__(self, org_id: int | None = None) -> None:
        extra = f" (org_id={org_id})" if org_id is not None else ""
        super().__init__(
            f"GitHub App access has been revoked or suspended{extra}. "
            "Please reinstall the GitHub App from Settings > Integrations.",
            retryable=False,
            operation="get_credentials",
        )


class GitHubPermissionError(GitHubAutoFixError):
    """Insufficient permissions on the target repository."""

    def __init__(self, owner: str = "", repo: str = "", *, detail: str = "") -> None:
        target = f" {owner}/{repo}" if owner else ""
        msg = f"Insufficient GitHub permissions for repository{target}."
        if detail:
            msg += f" {detail}"
        super().__init__(msg, retryable=False, http_status=403, operation="api_request")


class GitHubRepositoryNotFoundError(GitHubAutoFixError):
    """Target repository does not exist or is not accessible."""

    def __init__(self, owner: str = "", repo: str = "") -> None:
        target = f" {owner}/{repo}" if owner else ""
        super().__init__(
            f"GitHub repository{target} was not found or is not accessible to the connected GitHub App.",
            retryable=False,
            http_status=404,
            operation="api_request",
        )


class GitHubRateLimitError(GitHubAutoFixError):
    """GitHub API rate limit exceeded."""

    def __init__(self, retry_after: float | None = None) -> None:
        msg = "GitHub API rate limit exceeded."
        if retry_after is not None:
            msg += f" Retry after {retry_after:.0f}s."
        super().__init__(msg, retryable=True, http_status=429, operation="api_request")
        self.retry_after = retry_after


class GitHubTransientError(GitHubAutoFixError):
    """Temporary GitHub API failure (5xx, network)."""

    def __init__(self, detail: str = "", *, http_status: int | None = None) -> None:
        msg = "GitHub API is temporarily unavailable."
        if detail:
            msg += f" {detail}"
        super().__init__(msg, retryable=True, http_status=http_status, operation="api_request")


class GitHubValidationError(GitHubAutoFixError):
    """GitHub rejected the request due to validation (422)."""

    def __init__(self, detail: str = "") -> None:
        msg = "GitHub rejected the request due to a validation error."
        if detail:
            msg += f" {detail}"
        super().__init__(msg, retryable=False, http_status=422, operation="api_request")


class GitHubPRCreationError(GitHubAutoFixError):
    """PR could not be created despite valid credentials."""

    def __init__(self, detail: str = "") -> None:
        msg = "Failed to create pull request on GitHub."
        if detail:
            msg += f" {detail}"
        super().__init__(msg, retryable=False, operation="create_pr")
