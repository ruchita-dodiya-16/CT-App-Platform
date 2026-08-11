"""Typed exceptions for the SDK."""

from __future__ import annotations


class BrainError(Exception):
    """Base error."""


class BrainHttpError(BrainError):
    def __init__(self, *, status: int, body: object, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.body = body


class BrainRateLimitError(BrainHttpError):
    """429 from the API."""


class BrainTimeoutError(BrainError):
    """Network or server timeout."""
