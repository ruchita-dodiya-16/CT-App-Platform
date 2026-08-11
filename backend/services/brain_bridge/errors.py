"""Error types used by the backend-to-brain bridge."""


class BrainBridgeError(RuntimeError):
    """Base class for bridge delivery failures."""


class BrainBridgeRetryableError(BrainBridgeError):
    """Retryable transport or temporary downstream failure."""


class BrainBridgePermanentError(BrainBridgeError):
    """Permanent contract or downstream validation failure."""


class BrainBridgeAuthError(BrainBridgeError):
    """Authentication or authorization failure."""
