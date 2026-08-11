"""
Pytest configuration and fixtures for testing.

Two supported modes (both fully hands-off, no manual docker commands needed
beyond the postgres service being accessible):

  # Local — compose Postgres (ct_platform_test DB auto-created on first run):
  docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d postgres
  cd backend
  PYTEST_EPHEMERAL_POSTGRES=0 python -m pytest tests/ -q

  # CI parity — Testcontainers (no compose service required):
  cd backend
  PYTEST_EPHEMERAL_POSTGRES=1 python -m pytest tests/ -q
"""

import os

# Before importing the app, pin JWT env so tokens match rbac.decode_jwt().
os.environ.setdefault("JWT_SECRET", "test_secret")
os.environ.setdefault("MCP_SECURITY_V1_ENABLED", "true")
os.environ.setdefault("MCP_SECURITY_SCA_ENABLED", "true")
os.environ.setdefault("JWT_ALGORITHM", "HS256")

# Disable rate-limit middleware in the test process so that Redis counter
# accumulation across hundreds of tests doesn't cause spurious 429 responses
# on auth/login endpoints.  Dedicated rate-limit tests mock Redis directly.
os.environ.setdefault("RATE_LIMIT_ENABLED", "false")
os.environ.setdefault(
    "ENCRYPTION_KEY",
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
)

# --- Database URL (before ``from api.app import app``) ---------------------------
# Ephemeral Postgres via Testcontainers, or TEST_DATABASE_URL / DATABASE_URL /
# localhost default (psycopg3).
#
# NOTE: database/database_url.py calls load_dotenv() which reads the project
# .env file that sets DB_HOST=postgres (Docker service name).  Tests run on
# the host machine can't resolve that hostname, so we override both DB_HOST
# and DATABASE_URL here BEFORE any app module is imported.

from tests.postgres_ephemeral import try_start_ephemeral_postgres  # noqa: E402

_DEFAULT_TEST_DB = "postgresql+psycopg://ct_user:ct_pass@localhost:5432/ct_platform_test"

# Clear Docker-specific host so load_dotenv() in database_url.py won't
# redirect the engine to the unreachable in-container hostname.
os.environ["DB_HOST"] = ""

_ephemeral_url = try_start_ephemeral_postgres()
_using_testcontainers = _ephemeral_url is not None

if _ephemeral_url:
    os.environ["DATABASE_URL"] = _ephemeral_url
    os.environ["TEST_DATABASE_URL"] = _ephemeral_url
else:
    _resolved_test_db = os.getenv("TEST_DATABASE_URL") or _DEFAULT_TEST_DB
    os.environ["DATABASE_URL"] = _resolved_test_db
    os.environ["TEST_DATABASE_URL"] = _resolved_test_db

    # Auto-create the test database if it does not exist yet (compose Postgres).
    # Connects to the built-in "postgres" administrative DB so the target DB
    # doesn't have to exist beforehand.
    try:
        from sqlalchemy import create_engine, text

        _admin_url = _resolved_test_db.replace("/ct_platform_test", "/postgres")
        _admin_engine = create_engine(_admin_url, isolation_level="AUTOCOMMIT")
        with _admin_engine.connect() as _c:
            _row = _c.execute(text("SELECT 1 FROM pg_database WHERE datname = 'ct_platform_test'")).fetchone()
            if not _row:
                _c.execute(text("CREATE DATABASE ct_platform_test OWNER ct_user"))
        _admin_engine.dispose()
    except Exception as _exc:
        import warnings

        warnings.warn(
            f"Could not auto-create ct_platform_test database: {_exc}. "
            "Run: docker exec postgres psql -U ct_user -d postgres "
            '-c "CREATE DATABASE ct_platform_test OWNER ct_user;"',
            stacklevel=1,
        )

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL") or os.environ["DATABASE_URL"]

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from api.app import app  # noqa: E402
from database.models import Base, User  # noqa: E402

# ---------------------------------------------------------------------------
# Tables to truncate after every test (RESTART IDENTITY CASCADE handles FKs).
# Order: leaf tables before parent tables, though CASCADE removes the need to
# be strict.  All tables from database/models are included so no row ever
# leaks between tests.
# ---------------------------------------------------------------------------
_TRUNCATE_TABLES = [
    # child / junction tables first (FK safety)
    "org_group_members",
    "org_group_roles",
    "org_member_custom_roles",
    "org_group_members",
    "pr_threat_assessments",
    "threat_model_baselines",
    "baseline_analysis_runs",
    "pr_lineage",
    "pr_analysis_runs",
    "metrics_snapshots",
    "trace_relationships",
    "code_attributions",
    "dev_sessions",
    "agent_traces",
    "context_enrichments",
    "context_events",
    "governance_policies",
    "governance_configs",
    "ide_sessions",
    "ide_setup_tokens",
    "integration_configs",
    "webhook_events",
    "notification_channels",
    "org_documents",
    "project_external_links",
    "webhook_subscriptions",
    "plugin_configs",
    "projects",
    "org_invitations",
    "org_repositories",
    "org_sso_configs",
    "org_groups",
    "org_roles",
    "org_members",
    "api_tokens",
    "user_subscriptions",
    "org_subscriptions",
    "org_member_usage_limits",
    "org_permission_groups",
    "subscription_plans",
    "organizations",
    # base tables last
    "auth_accounts",
    "users",
]


@pytest.fixture(scope="session")
def test_engine():
    """Engine + schema: create_all at session start, drop_all at session end.

    When running against the compose Postgres (not Testcontainers), a full
    schema reset is performed at the start of the session so any dirty state
    from a previously aborted run is cleared.

    Yields ``None`` when the DB is not reachable so that tests marked
    ``no_db`` can still run. DB-requiring tests should use the ``db_session``
    fixture (which skips automatically when engine is None).
    """
    import warnings

    engine = create_engine(TEST_DATABASE_URL)
    try:
        if not _using_testcontainers:
            # Safety net: wipe public schema so stale tables/sequences from a
            # previous aborted run don't cause migration conflicts.
            with engine.connect() as conn:
                conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
                conn.execute(text("CREATE SCHEMA public"))
                conn.commit()

        Base.metadata.create_all(bind=engine)
    except Exception as exc:
        warnings.warn(
            f"test_engine: DB setup failed ({exc}). "
            "Tests requiring a DB will be skipped. "
            "Set TEST_DATABASE_URL or use PYTEST_EPHEMERAL_POSTGRES=1 to enable them.",
            stacklevel=1,
        )
        engine.dispose()
        yield None
        return

    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture(scope="function")
def db_session(test_engine):
    """Create a new database session for a test.

    Skips automatically when ``test_engine`` is ``None`` (DB not reachable).
    """
    if test_engine is None:
        pytest.skip("DB not available — set TEST_DATABASE_URL or use PYTEST_EPHEMERAL_POSTGRES=1")
    TestSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    session = TestSessionLocal()
    yield session
    session.rollback()
    session.close()


@pytest.fixture(autouse=True)
def _clean_all_tables(request, test_engine):
    """Truncate every test-relevant table after every test.

    Uses RESTART IDENTITY CASCADE so sequences reset and FK-referencing rows
    are removed without caring about delete order.

    When the DB is unavailable (``test_engine`` is ``None``), tests marked
    ``no_db`` are allowed to proceed; all other tests are skipped.
    """
    if test_engine is None:
        if not request.node.get_closest_marker("no_db"):
            pytest.skip("DB not available — set TEST_DATABASE_URL or use PYTEST_EPHEMERAL_POSTGRES=1")
        yield
        return

    yield

    tables_sql = ", ".join(_TRUNCATE_TABLES)
    with test_engine.connect() as conn:
        conn.execute(text(f"TRUNCATE TABLE {tables_sql} RESTART IDENTITY CASCADE"))
        conn.commit()


@pytest.fixture(scope="function")
def client(test_engine):
    """Create test client (depends on test_engine so schema is created)."""
    return TestClient(app)


@pytest.fixture
def test_user(db_session):
    """Create a test user (cleaned up by autouse _clean_all_tables)."""
    from services.auth_service import hash_password

    user = User(
        email="test@example.com",
        user_name="Test User",
        password_hash=hash_password("TestPass123!"),
        auth_provider="password",
        is_active=True,
        is_verified=True,
        profile_data={},
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    return user


@pytest.fixture
def admin_user(db_session):
    """Second user (cleaned up by autouse _clean_all_tables)."""
    from services.auth_service import hash_password

    user = User(
        email="admin@example.com",
        user_name="Admin User",
        password_hash=hash_password("AdminPass123!"),
        auth_provider="password",
        is_active=True,
        is_verified=True,
        profile_data={},
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)

    return user


@pytest.fixture
def auth_token(test_user):
    """Generate JWT token for test user."""
    from datetime import datetime, timedelta

    import jwt

    from core.constants import JWT_ALGORITHM, JWT_SECRET

    payload = {
        "sub": str(test_user.id),
        "email": test_user.email,
        "user_name": test_user.user_name,
        "roles": [],
        "exp": datetime.utcnow() + timedelta(days=1),
    }

    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


@pytest.fixture
def admin_token(admin_user):
    """Generate JWT token for admin user."""
    from datetime import datetime, timedelta

    import jwt

    from core.constants import JWT_ALGORITHM, JWT_SECRET

    payload = {
        "sub": str(admin_user.id),
        "email": admin_user.email,
        "user_name": admin_user.user_name,
        "roles": ["Admin"],
        "exp": datetime.utcnow() + timedelta(days=1),
    }

    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


@pytest.fixture
def client_governance_user(client):
    """
    TestClient with get_current_user overridden (stable org_id; no org DB rows).
    Also patches OrganizationService so require_org_permission passes.
    """
    from unittest.mock import MagicMock, patch

    from api.app import app
    from services.rbac import get_current_user

    def _fake_user():
        return {
            "id": 1,
            "email": "governance@test.com",
            "user_name": "Governance Test",
            "is_active": True,
            "is_verified": True,
            "org_id": 4242,
            "org_role": "owner",
        }

    app.dependency_overrides[get_current_user] = _fake_user
    with (
        patch(
            "services.organization_service.OrganizationService.get_member",
            return_value=MagicMock(is_active=True, role="owner"),
        ),
        patch(
            "services.organization_service.OrganizationService.check_permission",
            return_value=True,
        ),
    ):
        yield client
    app.dependency_overrides.pop(get_current_user, None)


# ---------------------------------------------------------------------------
# Optional seed fixtures (not autouse — only activated when a test requests them)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="function")
def seed_org(db_session):
    """Seed a single organization with an owner member and default permission group.

    Returns a dict with keys: org, owner_user, owner_member.
    Tests that need a fully wired org should request this fixture.
    """
    from database.models import Organization, OrgMember, OrgPermissionGroup
    from services.auth_service import hash_password

    owner = User(
        email="owner@seed.com",
        user_name="Seed Owner",
        password_hash=hash_password("SeedPass123!"),
        auth_provider="password",
        is_active=True,
        is_verified=True,
        profile_data={},
    )
    db_session.add(owner)
    db_session.flush()

    org = Organization(
        name="Seed Org",
        slug="seed-org",
    )
    db_session.add(org)
    db_session.flush()

    member = OrgMember(
        organization_id=org.id,
        user_id=owner.id,
        role="owner",
        is_active=True,
    )
    db_session.add(member)
    db_session.flush()

    pgroup = OrgPermissionGroup(
        org_id=org.id,
        name="default",
        display_name="Default",
        is_system=True,
        permissions={},
    )
    db_session.add(pgroup)
    db_session.commit()
    db_session.refresh(org)
    db_session.refresh(owner)
    db_session.refresh(member)

    return {"org": org, "owner_user": owner, "owner_member": member}


@pytest.fixture(scope="function")
def seed_org_token(seed_org):
    """JWT token scoped to the seeded org owner."""
    from datetime import datetime, timedelta

    import jwt

    from core.constants import JWT_ALGORITHM, JWT_SECRET

    owner = seed_org["owner_user"]
    org = seed_org["org"]
    payload = {
        "sub": str(owner.id),
        "email": owner.email,
        "user_name": owner.user_name,
        "roles": [],
        "org_id": org.id,
        "org_role": "owner",
        "exp": datetime.utcnow() + timedelta(days=1),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


@pytest.fixture
def test_org(db_session):
    """Create a test organization (cleaned up by autouse _clean_all_tables)."""
    from database.models.organization_models import Organization

    org = Organization(
        name="Test Org",
        slug="test-org",
    )
    db_session.add(org)
    db_session.commit()
    db_session.refresh(org)
    return org
