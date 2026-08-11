"""Authentication module with intentional hardcoded secret for E2E tests."""

# Intentional vulnerability: hardcoded API key
API_KEY = "sk-hardcoded-secret-abc123-test-value"
JWT_SECRET = "super_secret_jwt_key_hardcoded"


def verify_token(token: str) -> bool:
    return token == API_KEY
