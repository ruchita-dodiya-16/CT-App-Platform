"""JWT auth utilities (decode / verify / claims model).

For FastAPI Depends callables, use ``brain_api.dependencies.auth``.
"""

from brain_api.auth.jwt import JWTClaims, verify_jwt

__all__ = ["JWTClaims", "verify_jwt"]
