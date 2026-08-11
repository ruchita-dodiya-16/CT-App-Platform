"""
Circuit breaker pattern for external service calls.

Prevents cascade failures when external services are down.
"""

import threading
import time
from enum import Enum
from functools import wraps
from typing import Callable, TypeVar

T = TypeVar("T")


class CircuitState(Enum):
    CLOSED = "closed"  # Normal operation
    OPEN = "open"  # Failing, reject requests
    HALF_OPEN = "half_open"  # Testing if service recovered


class CircuitOpenError(Exception):
    """Raised when circuit breaker is open."""

    pass


class CircuitBreaker:
    """
    Circuit breaker to prevent cascade failures.

    States:
    - CLOSED: Normal operation, requests pass through
    - OPEN: Service failing, requests rejected immediately
    - HALF_OPEN: Testing recovery, limited requests allowed

    Usage:
        @claude_circuit
        def call_claude_api():
            ...

        # Or manually:
        if claude_circuit.can_execute():
            try:
                result = call_api()
                claude_circuit.record_success()
            except Exception:
                claude_circuit.record_failure()
                raise
    """

    def __init__(
        self,
        name: str,
        failure_threshold: int = 5,
        recovery_timeout: int = 30,
        half_open_requests: int = 3,
    ):
        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = recovery_timeout
        self.half_open_requests = half_open_requests

        self._state = CircuitState.CLOSED
        self._failure_count = 0
        self._success_count = 0
        self._last_failure_time = 0
        self._half_open_successes = 0
        self._lock = threading.RLock()

    @property
    def state(self) -> CircuitState:
        """Get current state, transitioning if needed."""
        with self._lock:
            if self._state == CircuitState.OPEN:
                elapsed = time.time() - self._last_failure_time
                if elapsed > self.recovery_timeout:
                    self._state = CircuitState.HALF_OPEN
                    self._half_open_successes = 0
            return self._state

    def record_success(self):
        """Record successful call."""
        with self._lock:
            self._success_count += 1
            if self._state == CircuitState.HALF_OPEN:
                self._half_open_successes += 1
                if self._half_open_successes >= self.half_open_requests:
                    self._state = CircuitState.CLOSED
                    self._failure_count = 0
            elif self._state == CircuitState.CLOSED:
                self._failure_count = 0

    def record_failure(self):
        """Record failed call."""
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()

            if self._state == CircuitState.HALF_OPEN:
                self._state = CircuitState.OPEN
            elif self._failure_count >= self.failure_threshold:
                self._state = CircuitState.OPEN

    def can_execute(self) -> bool:
        """Check if request should be allowed."""
        return self.state != CircuitState.OPEN

    def stats(self) -> dict:
        """Get circuit breaker statistics."""
        with self._lock:
            return {
                "name": self.name,
                "state": self._state.value,
                "failure_count": self._failure_count,
                "success_count": self._success_count,
                "failure_threshold": self.failure_threshold,
                "recovery_timeout": self.recovery_timeout,
            }

    def reset(self):
        """Manually reset circuit breaker."""
        with self._lock:
            self._state = CircuitState.CLOSED
            self._failure_count = 0
            self._half_open_successes = 0

    def __call__(self, func: Callable[..., T]) -> Callable[..., T]:
        """Decorator to wrap function with circuit breaker."""

        @wraps(func)
        def wrapper(*args, **kwargs):
            if not self.can_execute():
                raise CircuitOpenError(
                    f"Circuit '{self.name}' is open. Service unavailable, retry after {self.recovery_timeout}s"
                )

            try:
                result = func(*args, **kwargs)
                self.record_success()
                return result
            except Exception:
                self.record_failure()
                raise

        return wrapper

    def __enter__(self):
        """Context manager entry."""
        if not self.can_execute():
            raise CircuitOpenError(f"Circuit '{self.name}' is open")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        if exc_type is None:
            self.record_success()
        else:
            self.record_failure()
        return False


# Pre-configured circuit breakers for external services
claude_circuit = CircuitBreaker(
    name="claude_api",
    failure_threshold=3,
    recovery_timeout=60,
    half_open_requests=2,
)

slack_circuit = CircuitBreaker(
    name="slack_webhook",
    failure_threshold=5,
    recovery_timeout=30,
    half_open_requests=3,
)

github_circuit = CircuitBreaker(
    name="github_api",
    failure_threshold=5,
    recovery_timeout=30,
    half_open_requests=3,
)

google_chat_circuit = CircuitBreaker(
    name="google_chat_webhook",
    failure_threshold=5,
    recovery_timeout=30,
    half_open_requests=3,
)


def get_all_circuit_stats() -> dict:
    """Get statistics for all circuit breakers."""
    return {
        "claude": claude_circuit.stats(),
        "slack": slack_circuit.stats(),
        "github": github_circuit.stats(),
        "google_chat": google_chat_circuit.stats(),
    }
