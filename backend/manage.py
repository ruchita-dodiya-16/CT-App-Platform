#!/usr/bin/env python3
"""
CognitivTrust Platform Management CLI

Platform-wide Role/UserRole tables are removed; access is org-scoped (OrgMember / OrgRole).

Usage:
    # Create a full account: user + organization + owner membership + Brain-ready org config
    python manage.py create-account --email admin@example.com --password "SecurePass123!" --name "Admin User" --org-name "Acme"

    # Create a user (password auth); grant access via org membership in the app or DB.
    python manage.py create-admin --email admin@example.com --password "SecurePass123!" --name "Admin User"

    # assign-role / remove-role / list-roles: legacy no-ops (see messages)

    # Reset user password
    python manage.py reset-password --email user@example.com --password "NewSecurePass123!"

    # List users (no platform roles column)
    python manage.py list-users

    # Create platform-style user record (same as create-admin; no CT role table)
    python manage.py create-platform-admin --email ct-admin@cognitivtrust.com --role CTAdmin --password "..."
"""

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv

load_dotenv()

from passlib.context import CryptContext

from database.db import SessionLocal
from database.models import User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

BRAIN_ORG_FEATURES = (
    "brain",
    "brain_proxy",
    "brain_ask",
    "brain_pr_analysis",
    "brain_ide_guidance",
    "brain_phase3",
    "brain_governance",
    "brain_slack",
    "brain_change_view",
    "brain_verify_agent",
    "brain_compliance",
    "brain_provenance",
    "brain_nl_query",
    "brain_slack_backfill",
    "brain_slack_reactions",
    "brain_proactive",
    "brain_repo_rbac",
)

BRAIN_ENV_FLAGS = (
    "BRAIN_ENABLED",
    "BRAIN_PR_ANALYSIS",
    "BRAIN_IDE_GUIDANCE",
    "BRAIN_PHASE3",
    "BRAIN_GOVERNANCE",
    "BRAIN_SLACK",
    "BRAIN_CHANGE_VIEW",
    "BRAIN_VERIFY_AGENT",
    "BRAIN_COMPLIANCE",
    "BRAIN_PROVENANCE",
    "BRAIN_NL_QUERY",
    "BRAIN_ASK_ENABLED",
    "BRAIN_SLACK_BACKFILL",
    "BRAIN_SLACK_REACTIONS",
    "BRAIN_PROACTIVE",
    "BRAIN_REPO_RBAC_ENFORCE",
)


def get_user_by_email(db, email: str):
    """Get user by email."""
    return db.query(User).filter(User.email == email).first()


def create_admin(email: str, password: str, name: str):
    """Create a new user (password auth). Assign org roles in the product or via org APIs."""
    with SessionLocal() as db:
        existing = get_user_by_email(db, email)
        if existing:
            print(f"❌ User with email '{email}' already exists (ID: {existing.id})")
            return False

        user = User(
            email=email,
            user_name=name,
            password_hash=pwd_context.hash(password),
            auth_provider="password",
            is_active=True,
            is_verified=True,
        )
        db.add(user)
        db.commit()

        print("✅ User created successfully!")
        print(f"   ID: {user.id}")
        print(f"   Email: {user.email}")
        print(f"   Name: {user.user_name}")
        print("   Note: Platform roles removed — add this user to an org with the desired OrgRole.")
        return True


def assign_role(email: str, role_name: str):
    """Deprecated: platform roles removed."""
    print("ℹ️  Platform Role/UserRole tables are removed.")
    print("   Use organization membership and OrgRole in the API or admin UI.")
    return False


def remove_role(email: str, role_name: str):
    """Deprecated: platform roles removed."""
    print("ℹ️  Platform Role/UserRole tables are removed.")
    print("   Adjust organization membership / org roles instead.")
    return False


def list_available_roles(db=None):
    """No platform roles."""
    return []


def list_roles():
    """List platform roles (none)."""
    print("\n📋 Platform roles: none (use per-organization roles).")
    print()


def list_users():
    """List all users."""
    with SessionLocal() as db:
        users = db.query(User).order_by(User.id).all()

        if not users:
            print("❌ No users found")
            return

        print("\n👥 Users:")
        print("=" * 80)
        print(f"{'ID':<6} {'Email':<40} {'Name':<20}")
        print("-" * 80)

        for user in users:
            print(f"{user.id:<6} {user.email:<40} {(user.user_name or 'N/A'):<20}")

        print()


def create_platform_admin(email: str, role_name: str, name: str = None, password: str = None):
    """Create or ensure user exists and store platform_role in profile_data."""
    valid_roles = ["CTAdmin", "CTSales", "CTSupport"]
    if role_name not in valid_roles:
        print(f"❌ Invalid label. Must be one of: {', '.join(valid_roles)}")
        return False

    with SessionLocal() as db:
        user = get_user_by_email(db, email)

        if not user:
            if not password:
                print(f"❌ User '{email}' not found. Provide --password to create new user.")
                return False

            user = User(
                email=email,
                user_name=name or email.split("@")[0],
                password_hash=pwd_context.hash(password),
                auth_provider="password",
                is_active=True,
                is_verified=True,
                profile_data={"platform_role": role_name},
            )
            db.add(user)
            db.flush()
            print(f"✅ Created new user: {email}")
        else:
            profile = dict(user.profile_data or {})
            profile["platform_role"] = role_name
            user.profile_data = profile

        db.commit()

        print("✅ User record ready.")
        print(f"   Email: {email}")
        print(f"   Platform role: {role_name} (stored in profile_data).")
        return True


def _json_dict(value):
    """Return a mutable dict for JSON columns that may be NULL or non-dict."""
    return dict(value) if isinstance(value, dict) else {}


def _ensure_default_org_roles(db, org_id: int):
    """Seed/update the built-in OrgRole rows so org RBAC has full permissions."""
    from core.constants import DEFAULT_ORG_ROLES
    from database.models.organization_models import OrgRole

    for role_data in DEFAULT_ORG_ROLES:
        role = (
            db.query(OrgRole)
            .filter(OrgRole.organization_id == org_id, OrgRole.name == role_data["name"])
            .first()
        )
        permissions = {
            resource: list(actions)
            for resource, actions in (role_data.get("permissions") or {}).items()
        }
        if role:
            role.display_name = role_data.get("display_name")
            role.description = role_data.get("description")
            role.permissions = permissions
            role.priority = role_data.get("priority", 0)
            role.is_system = role_data.get("is_system", True)
            continue

        db.add(
            OrgRole(
                organization_id=org_id,
                name=role_data["name"],
                display_name=role_data.get("display_name"),
                description=role_data.get("description"),
                permissions=permissions,
                priority=role_data.get("priority", 0),
                is_system=role_data.get("is_system", True),
            )
        )


def _enable_brain_for_org(org):
    """Persist per-org Brain capability hints; deployment env flags still gate runtime."""
    features = _json_dict(org.features)
    for key in BRAIN_ORG_FEATURES:
        features[key] = True
    org.features = features

    settings = _json_dict(org.settings)
    brain_settings = _json_dict(settings.get("brain"))
    brain_settings.update(
        {
            "enabled": True,
            "capabilities": list(BRAIN_ORG_FEATURES),
            "requires_env_flags": list(BRAIN_ENV_FLAGS),
        }
    )
    settings["brain"] = brain_settings
    org.settings = settings


def _print_brain_runtime_status():
    enabled = [name for name in BRAIN_ENV_FLAGS if os.getenv(name, "").lower() in ("1", "true", "yes", "on")]
    missing = [name for name in BRAIN_ENV_FLAGS if name not in enabled]
    if not missing:
        print("  Brain Runtime: all known BRAIN_* flags are enabled in this process")
        return
    print("  Brain Runtime: org is Brain-ready; set these env flags to enable every Brain path:")
    print(f"    {', '.join(missing)}")


def _emit_account_bootstrap_to_brain(
    *,
    org_id: int,
    org_name: str,
    org_slug: str,
    user_id: int,
    email: str,
    display_name: str,
    org_role: str,
) -> str:
    """Best-effort Brain seed so a new account has an initial org document."""
    from datetime import datetime, timezone

    try:
        from services.brain_bridge import flags, fork_emit_raw_docs
    except Exception:
        return "unavailable"

    if not flags.enabled:
        return "disabled"

    event_time = datetime.now(timezone.utc).isoformat()
    try:
        fork_emit_raw_docs(
            {
                "org_id": org_id,
                "kind": "document_created",
                "event_time": event_time,
                "actor": "manage.py",
                "repo": "",
                "source": "platform_account_bootstrap",
                "external_id": f"org:{org_id}:account-bootstrap",
                "payload": {
                    "title": f"{org_name} account bootstrap",
                    "summary": "Platform account created with owner access and Brain capabilities enabled.",
                    "authors": [email],
                    "tags": ["account_bootstrap", "brain_enabled", org_role],
                    "body_excerpt": (
                        f"Organization {org_name} ({org_slug}) was bootstrapped for user "
                        f"{display_name} <{email}> (user_id={user_id}) with org role {org_role}."
                    ),
                },
            }
        )
    except Exception:
        return "failed"
    return "emitted"


def create_account(
    email: str,
    password: str,
    name: str = None,
    org_name: str = None,
    org_slug: str = None,
    org_role: str = "owner",
    platform_role: str = "CTAdmin",
    enable_brain: bool = True,
):
    """
    Create a complete account: password user, organization, owner/admin membership,
    system org roles, and Brain-ready org config.

    Idempotent — safe to run multiple times.
    """
    from datetime import datetime, timezone

    from database.models.organization_models import (
        Organization,
        OrgMember,
    )

    display_name = name or email.split("@")[0]
    org_name = org_name or display_name
    org_slug = org_slug or org_name.lower().replace(" ", "-")

    with SessionLocal() as db:
        user = get_user_by_email(db, email)
        created_user = False
        if not user:
            user = User(
                email=email,
                user_name=display_name,
                password_hash=pwd_context.hash(password),
                auth_provider="password",
                is_active=True,
                is_verified=True,
                profile_data={"platform_role": platform_role},
            )
            db.add(user)
            db.flush()
            created_user = True
            print(f"✅ Created user: {email}")
        else:
            profile = _json_dict(user.profile_data)
            profile["platform_role"] = platform_role
            user.profile_data = profile
            if not user.is_active:
                user.is_active = True
            if not user.is_verified:
                user.is_verified = True
            print(f"ℹ️  User {email} already exists (ID: {user.id}) — updated account metadata.")

        org = db.query(Organization).filter(Organization.slug == org_slug).first()
        if not org:
            org = Organization(
                name=org_name,
                slug=org_slug,
                display_name=org_name,
                subscription_tier="enterprise",
                subscription_data={"tier": "enterprise"},
                status="active",
                onboarded_by=user.id,
                onboarded_at=datetime.now(timezone.utc),
            )
            db.add(org)
            db.flush()
            print(f"✅ Created organization: {org_name} (slug: {org_slug})")
        else:
            org.status = "active"
            org.subscription_tier = "enterprise"
            print(f"ℹ️  Organization '{org.slug}' already exists (ID: {org.id}).")

        _ensure_default_org_roles(db, org.id)

        if enable_brain:
            _enable_brain_for_org(org)

        existing_membership = (
            db.query(OrgMember)
            .filter(
                OrgMember.organization_id == org.id,
                OrgMember.user_id == user.id,
            )
            .first()
        )
        if not existing_membership:
            db.add(
                OrgMember(
                    organization_id=org.id,
                    user_id=user.id,
                    role=org_role,
                    is_active=True,
                )
            )
            print(f"✅ Added {email} as {org_role} of '{org.slug}'.")
        else:
            if existing_membership.role != org_role:
                existing_membership.role = org_role
                print(f"ℹ️  Updated {email} to {org_role} in '{org.slug}'.")
            else:
                print(f"ℹ️  {email} is already {org_role} of '{org.slug}'.")
            if not existing_membership.is_active:
                existing_membership.is_active = True

        org_id = org.id
        user_id = user.id
        db.commit()

    brain_emit_status = "skipped"
    if enable_brain:
        brain_emit_status = _emit_account_bootstrap_to_brain(
            org_id=org_id,
            org_name=org_name,
            org_slug=org_slug,
            user_id=user_id,
            email=email,
            display_name=display_name,
            org_role=org_role,
        )

    print()
    print("=" * 56)
    print("  🧠 ACCOUNT READY")
    print("=" * 56)
    print(f"  Email        : {email}")
    print(f"  Name         : {display_name}")
    print(f"  Platform Role: {platform_role}")
    print(f"  Organization : {org_name} ({org_slug})")
    print(f"  Org Role     : {org_role}")
    print(f"  Brain Config : {'enabled for org' if enable_brain else 'not changed'}")
    print(f"  Brain Emit   : {brain_emit_status}")
    if created_user:
        print("  Password     : (as provided)")
    if enable_brain:
        _print_brain_runtime_status()
    print("=" * 56)
    print()
    return True


def create_superuser(
    email: str,
    password: str,
    name: str = None,
    org_name: str = None,
    org_slug: str = None,
    enable_brain: bool = True,
):
    """
    Create a platform superuser (CTAdmin) with full access.

    This is the fastest way to bootstrap a fresh deployment:
      1. Creates the user (or reuses if email exists).
      2. Sets platform_role = CTAdmin in profile_data.
      3. Creates a default organization (or uses the provided one).
      4. Adds the user as the org owner.

    Idempotent — safe to run multiple times.
    """
    return create_account(
        email=email,
        password=password,
        name=name,
        org_name=org_name or "CognitivTrust",
        org_slug=org_slug or "cognitivtrust",
        org_role="owner",
        platform_role="CTAdmin",
        enable_brain=enable_brain,
    )


def reset_password(email: str, password: str, force: bool = False):
    """Reset password for a user."""
    import secrets

    with SessionLocal() as db:
        user = get_user_by_email(db, email)
        if not user:
            print(f"❌ User with email '{email}' not found")
            return False

        if user.auth_provider and user.auth_provider not in ["password", "local"]:
            if not force:
                print(f"⚠️  User uses '{user.auth_provider}' authentication, not password.")
                print("   Use --force to set password anyway (will enable password login).")
                return False
            print(f"⚠️  Converting user from '{user.auth_provider}' to password authentication")
            user.auth_provider = "password"

        if not password:
            password = secrets.token_urlsafe(16)
            print(f"🔑 Generated password: {password}")

        user.password_hash = pwd_context.hash(password)
        db.commit()

        print(f"✅ Password reset successfully for user '{email}'")
        print(f"   User ID: {user.id}")
        print(f"   Name: {user.user_name or 'N/A'}")
        return True


def generate_password():
    """Generate a secure random password."""
    import secrets

    password = secrets.token_urlsafe(16)
    print(f"🔑 Generated password: {password}")
    return password


# ── Plugin registry commands ──────────────────────────────────────────────────


def plugins_list():
    """Print all plugins currently registered in this process."""
    from plugins.registry import PluginRegistry

    PluginRegistry.discover_and_register()
    plugins = PluginRegistry.list_all()

    if not plugins:
        print("No plugins registered.")
        return

    print(f"\n{'ID':<20} {'Display Name':<24} {'Category':<20} {'Capabilities'}")
    print("-" * 90)
    for p in sorted(plugins, key=lambda x: (x.category.value, x.plugin_id)):
        caps = ", ".join(sorted(c.value for c in p.capabilities))
        print(f"{p.plugin_id:<20} {p.display_name:<24} {p.category.value:<20} {caps}")
    print(f"\nTotal: {len(plugins)} plugin(s)\n")


def plugins_refresh(broadcast: bool = True, timeout: int = 10):
    """Send the reload_plugin_registry control command to all live Celery workers.

    Uses Celery's control channel (fanout exchange) — no task queue, no worker
    slots consumed. Each receiving worker re-runs discover_and_register() in its
    own process and replies with the updated plugin list.

    Pass --no-broadcast to skip the control broadcast and only refresh the local
    process (useful for smoke-testing without a running broker).
    """
    if not broadcast:
        from plugins.registry import PluginRegistry

        before = {p.plugin_id for p in PluginRegistry.list_all()}
        PluginRegistry.clear()
        PluginRegistry.discover_and_register()
        after = {p.plugin_id for p in PluginRegistry.list_all()}
        added = sorted(after - before)
        removed = sorted(before - after)
        print(f"Local registry refreshed. Plugins: {sorted(after)}")
        if added:
            print(f"  Added   : {added}")
        if removed:
            print(f"  Removed : {removed}")
        return

    try:
        from celery_app import celery as celery_app

        print(f"Broadcasting reload_plugin_registry control command to all workers (timeout={timeout}s)…")
        replies = celery_app.control.broadcast(
            "reload_plugin_registry",
            reply=True,
            timeout=timeout,
        )

        if not replies:
            print("No workers replied within the timeout. Are workers running?")
            return

        for reply in replies:
            for worker_name, result in reply.items():
                status = result.get("ok", False)
                plugins = result.get("plugins", [])
                added = result.get("added", [])
                removed = result.get("removed", [])
                pid = result.get("pid", "?")
                icon = "✓" if status else "✗"
                print(f"\n  {icon} {worker_name} (pid={pid})")
                print(f"    Plugins : {plugins}")
                if added:
                    print(f"    Added   : {added}")
                if removed:
                    print(f"    Removed : {removed}")
        print()

    except Exception as exc:
        print(f"Broadcast failed: {exc}")
        print("Tip: ensure the broker is reachable and workers are running.")


def main():
    parser = argparse.ArgumentParser(
        description="CognitivTrust Platform Management CLI",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Bootstrap a full account with Brain-ready org config:
  python manage.py create-account --email admin@acme.com --password "SecurePass!" --name "Admin" --org-name "Acme"

  # Bootstrap a superuser (fastest way to get started):
  python manage.py create-superuser --email admin@cognitivtrust.com --password "SecurePass!" --name "Admin"

  # With a custom organization:
  python manage.py create-superuser --email admin@acme.com --password "Pass!" --org-name "Acme" --org-slug "acme"

  # Create a regular user:
  python manage.py create-admin --email user@company.com --password "SecurePass123!" --name "User"

  # Assign CT team role to an existing user:
  python manage.py create-platform-admin --email sales@cognitivtrust.com --role CTSales

  # Reset password:
  python manage.py reset-password --email user@company.com --generate

  # List all registered plugins:
  python manage.py plugins list

  # Broadcast a live registry reload to all running Celery workers:
  python manage.py plugins refresh

  # Refresh local process only (no broker needed):
  python manage.py plugins refresh --no-broadcast
        """,
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    account_parser = subparsers.add_parser(
        "create-account",
        help="Bootstrap a user, organization, roles, and Brain-ready org config",
    )
    account_parser.add_argument("--email", required=True, help="Account owner email")
    account_parser.add_argument("--password", required=True, help="Account owner password")
    account_parser.add_argument("--name", help="Account owner display name")
    account_parser.add_argument("--org-name", required=True, help="Organization name")
    account_parser.add_argument("--org-slug", help="Organization slug (defaults to org-name)")
    account_parser.add_argument(
        "--org-role",
        default="owner",
        choices=["owner", "admin", "manager", "developer", "viewer", "guest"],
        help="Organization role for the user (default: owner)",
    )
    account_parser.add_argument(
        "--platform-role",
        default="CTAdmin",
        choices=["CTAdmin", "CTSales", "CTSupport"],
        help="Informational platform role stored in profile_data (default: CTAdmin)",
    )
    account_parser.add_argument(
        "--no-brain",
        action="store_true",
        help="Do not write Brain-ready feature/settings metadata or emit a bootstrap Brain event",
    )

    create_admin_parser = subparsers.add_parser("create-admin", help="Create a new user (password auth)")
    create_admin_parser.add_argument("--email", required=True, help="User email")
    create_admin_parser.add_argument("--password", required=True, help="User password")
    create_admin_parser.add_argument("--name", required=True, help="User display name")

    assign_role_parser = subparsers.add_parser("assign-role", help="Deprecated (platform roles removed)")
    assign_role_parser.add_argument("--email", required=True, help="User email")
    assign_role_parser.add_argument("--role", required=True, help="Ignored")

    remove_role_parser = subparsers.add_parser("remove-role", help="Deprecated (platform roles removed)")
    remove_role_parser.add_argument("--email", required=True, help="User email")
    remove_role_parser.add_argument("--role", required=True, help="Ignored")

    subparsers.add_parser("list-roles", help="Show note about org roles")

    subparsers.add_parser("list-users", help="List all users")

    platform_admin_parser = subparsers.add_parser(
        "create-platform-admin", help="Create user (CT* label is informational)"
    )
    platform_admin_parser.add_argument("--email", required=True, help="User email")
    platform_admin_parser.add_argument(
        "--role", required=True, choices=["CTAdmin", "CTSales", "CTSupport"], help="Informational label only"
    )
    platform_admin_parser.add_argument("--password", help="Password (required if user does not exist)")
    platform_admin_parser.add_argument("--name", help="User display name")

    reset_pw_parser = subparsers.add_parser("reset-password", help="Reset password for a user")
    reset_pw_parser.add_argument("--email", required=True, help="User email")
    reset_pw_parser.add_argument("--password", help="New password")
    reset_pw_parser.add_argument("--generate", action="store_true", help="Auto-generate a secure password")
    reset_pw_parser.add_argument(
        "--force", action="store_true", help="Force password reset even for SSO users (enables password login)"
    )

    subparsers.add_parser(
        "generate-password",
        help="Generate a secure random password",
    )

    su_parser = subparsers.add_parser(
        "create-superuser",
        help="Bootstrap a CTAdmin superuser with an org",
    )
    su_parser.add_argument(
        "--email",
        required=True,
        help="Superuser email",
    )
    su_parser.add_argument(
        "--password",
        required=True,
        help="Superuser password",
    )
    su_parser.add_argument(
        "--name",
        help="Display name (defaults to email prefix)",
    )
    su_parser.add_argument(
        "--org-name",
        help="Organization name (default: CognitivTrust)",
    )
    su_parser.add_argument(
        "--org-slug",
        help="Organization slug (default: cognitivtrust)",
    )
    su_parser.add_argument(
        "--no-brain",
        action="store_true",
        help="Do not write Brain-ready feature/settings metadata or emit a bootstrap Brain event",
    )

    plugins_parser = subparsers.add_parser(
        "plugins",
        help="Plugin registry commands",
    )
    plugins_sub = plugins_parser.add_subparsers(
        dest="plugins_command",
        help="plugins sub-command",
    )

    plugins_sub.add_parser(
        "list",
        help="List all plugins discoverable in this installation",
    )

    refresh_parser = plugins_sub.add_parser(
        "refresh",
        help="Reload the plugin registry in all live Celery workers",
    )
    refresh_parser.add_argument(
        "--no-broadcast",
        action="store_true",
        help="Refresh only the local process (no broker / workers required)",
    )
    refresh_parser.add_argument(
        "--timeout",
        type=int,
        default=10,
        metavar="SECONDS",
        help="How long to wait for worker replies (default: 10)",
    )

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    if args.command == "create-account":
        create_account(
            email=args.email,
            password=args.password,
            name=args.name,
            org_name=args.org_name,
            org_slug=args.org_slug,
            org_role=args.org_role,
            platform_role=args.platform_role,
            enable_brain=not args.no_brain,
        )
    elif args.command == "create-admin":
        create_admin(args.email, args.password, args.name)
    elif args.command == "assign-role":
        assign_role(args.email, args.role)
    elif args.command == "remove-role":
        remove_role(args.email, args.role)
    elif args.command == "list-roles":
        list_roles()
    elif args.command == "list-users":
        list_users()
    elif args.command == "create-platform-admin":
        create_platform_admin(args.email, args.role, args.name, args.password)
    elif args.command == "reset-password":
        password = args.password
        if args.generate:
            import secrets

            password = secrets.token_urlsafe(16)
        elif not password:
            import getpass

            password = getpass.getpass("Enter new password: ")
            if not password:
                print("❌ Password cannot be empty")
                return
            confirm = getpass.getpass("Confirm password: ")
            if password != confirm:
                print("❌ Passwords do not match")
                return
        reset_password(args.email, password, args.force)
    elif args.command == "generate-password":
        generate_password()
    elif args.command == "create-superuser":
        create_superuser(
            args.email,
            args.password,
            args.name,
            getattr(args, "org_name", None),
            getattr(args, "org_slug", None),
            enable_brain=not getattr(args, "no_brain", False),
        )
    elif args.command == "plugins":
        if not args.plugins_command:
            plugins_parser.print_help()
        elif args.plugins_command == "list":
            plugins_list()
        elif args.plugins_command == "refresh":
            plugins_refresh(
                broadcast=not args.no_broadcast,
                timeout=args.timeout,
            )


if __name__ == "__main__":
    main()
