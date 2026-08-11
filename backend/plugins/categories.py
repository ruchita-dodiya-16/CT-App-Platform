"""Plugin category and capability enums."""

from __future__ import annotations

from enum import Enum


class PluginCapability(Enum):
    """Capabilities a plugin can declare."""

    OAUTH = "oauth"
    WEBHOOKS = "webhooks"
    SEND_NOTIFICATIONS = "send_notifications"
    RECEIVE_EVENTS = "receive_events"
    READ_CONVERSATIONS = "read_conversations"
    FETCH_REPOS = "fetch_repos"
    FETCH_BRANCHES = "fetch_branches"
    CLONE_REPO = "clone_repo"
    FETCH_FILE_CONTENT = "fetch_file_content"
    FETCH_REPO_TREE = "fetch_repo_tree"
    FETCH_FILES_BATCH = "fetch_files_batch"
    CREATE_TICKETS = "create_tickets"
    UPDATE_TICKETS = "update_tickets"
    FETCH_TICKETS = "fetch_tickets"
    FETCH_PAGES = "fetch_pages"
    CREATE_PAGES = "create_pages"
    UPDATE_PAGES = "update_pages"
    SEARCH_CONTENT = "search_content"
    SEND_INSTRUCTIONS = "send_instructions"
    RECEIVE_INSTRUCTIONS = "receive_instructions"
    LIST_PULL_REQUESTS = "list_pull_requests"
    VERIFY_TOKEN = "verify_token"
    APP_INSTALL = "app_install"  # Plugin uses App-based installation (not user OAuth)


class PluginCategory(Enum):
    """Logical grouping for plugins."""

    PLATFORM = "platform"
    VERSION_CONTROL = "version_control"
    IDE = "ide"
    CHAT = "chat"
    TICKET_ORCHESTRATION = "ticket_orchestration"
    KNOWLEDGE_BASE = "knowledge_base"
    DEPLOYMENT = "deployment"


class CredentialType(Enum):
    """Type of credential a plugin uses."""

    OAUTH = "oauth"
    PAT = "pat"
    BOT_TOKEN = "bot_token"
    APP_PRIVATE_KEY = "app_key"
    API_KEY = "api_key"
    FORGE_SYSTEM_TOKEN = "forge_system_token"


CATEGORY_META: dict[str, dict] = {
    "platform": {
        "label": "Platform Integrations",
        "icon": "layers",
        "order": 5,
        "description": "Unified platform connectors spanning multiple products.",
    },
    "version_control": {
        "label": "Version Control",
        "icon": "git_branch",
        "order": 10,
        "description": "Source code hosting and version control systems.",
    },
    "ide": {
        "label": "IDE & Code Editors",
        "icon": "code",
        "order": 20,
        "description": "Integrated development environments and code editors.",
    },
    "chat": {
        "label": "Communication",
        "icon": "message_square",
        "order": 30,
        "description": "Team messaging and communication platforms.",
    },
    "ticket_orchestration": {
        "label": "Project Management",
        "icon": "kanban",
        "order": 40,
        "description": "Issue trackers and project management tools.",
    },
    "knowledge_base": {
        "label": "Knowledge Base",
        "icon": "book_open",
        "order": 50,
        "description": "Documentation and knowledge management systems.",
    },
    "deployment": {
        "label": "Deployment",
        "icon": "rocket",
        "order": 60,
        "description": "CI/CD and deployment platforms.",
    },
}
