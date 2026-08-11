# Smart Slack & GitHub Apps — Implementation Spec (build-ready)

> Companion to the plan `smart_slack_github_apps`. This is the **execution doc**: every file to create/modify, code snippets, the exact Slack/GitHub app setup actions you must perform, env vars, doc updates, tests, and per-subagent briefs. Target model for subagents: **claude-4.6-sonnet-medium-thinking**.
>
> Product decision (locked): **No general code-writing cloud agent.** We adapt Cursor's UX patterns onto CT's existing capabilities — PR security analysis, AutoFix, Brain Q&A/Ask, readiness, compliance/provenance. The bot **joins public channels directly**; we do not build private-channel onboarding flows.
>
> Source of UX parity: `docs/internal/cursor-slack-github-apps-reference.md`.

---

## 0. How to use this doc

- Each Phase is independently shippable behind a feature flag and has a **Definition of Done (DoD)**.
- "Modify" snippets reference existing files by path + approximate line; read the file first, match surrounding style.
- "New file" snippets are full enough to implement directly; keep imports lazy where the codebase does (avoid import cycles — see how `backend/tasks/webhook_tasks.py` imports services inside functions).
- Conventions to match:
  - Models: `from database.models.base import Base`, `Mapped` / `mapped_column` (see `backend/database/models/pr_analysis_models.py`).
  - Migrations: numbered `NNN_name.py`, string `revision` / `down_revision`, `JSONB` from `sqlalchemy.dialects.postgresql` (see `backend/alembic/versions/036_autofix_runs.py`). **Next revision = `041_conversation_layer`, down_revision = `040_repo_full_name_uniq`.**
  - Plugins read mode via `get_settings().is_on_prem`; secrets via `_save_secret_config` / `_load_secret_config`; tokens via `get_stored_token`.
  - HTTP: `httpx.AsyncClient`; tests mock it with `unittest.mock` (see `backend/tests/plugins/test_slack_plugin.py`).
- Branch/PR strategy: one PR per Phase (or per subagent workstream within a Phase). All behind flags; nothing changes default behavior until a flag is on.

---

## 1. Module map (new + touched files)

```
backend/
  services/conversation/                 # NEW shared interaction layer
    __init__.py
    intents.py            # Intent dataclass + enums + ConversationResult
    parser.py             # text -> Intent (mention strip, options, subcommands)
    router.py             # Intent -> handler dispatch (+ enqueue)
    routing.py            # repo/project resolution (5-signal)
    session_store.py      # CRUD over chat_agent_sessions
    status_reporter.py    # StatusReporter ABC + SlackStatusReporter + GitHubStatusReporter
    llm_gateway.py        # ConversationLLM (LiteLLM wrapper)
    rules.py              # bot_rules + .cognitivtrust/RULES.md loader
    handlers/
      __init__.py
      analyze.py  ask.py  autofix.py  explain.py  status.py
      readiness.py  compliance.py  settings.py  help.py
  tasks/conversation_tasks.py            # NEW Celery: handle_chat_command, advance_status
  database/models/conversation_models.py # NEW SQLAlchemy models
  database/repositories/conversation_repo.py # NEW repositories
  alembic/versions/041_conversation_layer.py # NEW migration
  api/v1/routes/bot_admin.py             # NEW admin REST API

  plugins/chat/slack/plugin.py           # MODIFY: route mention/message/reaction; Slack reporter helpers; scopes; manifest
  plugins/version_control/github/plugin.py # MODIFY: comment commands; check-run helper; sticky comment; manifest
  tasks/webhook_tasks.py                 # MODIFY: issue_comment branch -> conversation
  core/config.py                         # MODIFY: flags + Slack scopes
  celery_app.py                          # MODIFY: register conversation queue/module
  .env.example                           # MODIFY: new env vars
docs/                                    # MODIFY: setup + env-var docs (see §13)
```

---

## 2. Phase 0 — Foundations

**Goal:** contracts + data model + flags so every other agent can build against stable interfaces.

### 2.1 Config & feature flags — modify `backend/core/config.py`

Add fields near the existing Slack/GitHub blocks:

```python
# --- Conversation layer flags (smart apps) ---
CONVO_ENABLED: bool = field(default_factory=lambda: os.getenv("CONVO_ENABLED", "false").lower() == "true")
CONVO_SLACK: bool = field(default_factory=lambda: os.getenv("CONVO_SLACK", "false").lower() == "true")
CONVO_GITHUB: bool = field(default_factory=lambda: os.getenv("CONVO_GITHUB", "false").lower() == "true")
CONVO_ASK: bool = field(default_factory=lambda: os.getenv("CONVO_ASK", "false").lower() == "true")
GH_CHECK_RUNS: bool = field(default_factory=lambda: os.getenv("GH_CHECK_RUNS", "false").lower() == "true")
CONVO_LLM_MODEL: str = field(default_factory=lambda: os.getenv("CONVO_LLM_MODEL", "claude-4.5-sonnet"))
BOT_DISPLAY_HANDLE: str = field(default_factory=lambda: os.getenv("BOT_DISPLAY_HANDLE", "cognitivtrust"))
BOT_ADMIN_API_KEY: str = field(default_factory=lambda: os.getenv("BOT_ADMIN_API_KEY", ""))
```

Update Slack scopes default (existing `SLACK_BOT_SCOPES`). Add `app_mentions:read,reactions:read,reactions:write,files:write` to whatever the current value is. Keep `chat:write,chat:write.public,channels:read,channels:join,channels:history,groups:history,groups:read,im:history,im:read,im:write,mpim:history,mpim:read,users:read,users:read.email,commands`.

> A small helper `flags()` already exists for brain (`backend/services/brain_bridge/flags.py`). Mirror that pattern if you prefer a typed flags object for conversation, but plain settings fields are fine.

### 2.2 Migration — new `backend/alembic/versions/041_conversation_layer.py`

```python
"""Conversation layer tables (smart Slack/GitHub apps).

Revision ID: 041_conversation_layer
Revises: 040_repo_full_name_uniq
"""
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB
from alembic import op

revision = "041_conversation_layer"
down_revision = "040_repo_full_name_uniq"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_agent_sessions",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("surface", sa.String(16), nullable=False),          # 'slack' | 'github'
        sa.Column("request_id", sa.String(64), nullable=False, unique=True),  # uuid, for "view request id"
        sa.Column("channel_id", sa.String(64), nullable=True),        # slack channel / gh repo_full_name
        sa.Column("thread_ref", sa.String(128), nullable=True),       # slack thread_ts / gh "<repo>#<pr>"
        sa.Column("trigger_ref", sa.String(128), nullable=True),      # slack msg ts / gh comment id
        sa.Column("status_ref", sa.String(128), nullable=True),       # slack status msg ts / gh check_run_id / sticky comment id
        sa.Column("kind", sa.String(32), nullable=False),             # analyze|ask|autofix|explain|readiness|compliance
        sa.Column("status", sa.String(32), nullable=False, server_default="started"),
        sa.Column("target_project_id", sa.Integer, nullable=True),
        sa.Column("target_repo", sa.String(255), nullable=True),
        sa.Column("target_pr_number", sa.Integer, nullable=True),
        sa.Column("owner_external_user", sa.String(64), nullable=True),
        sa.Column("follow_up_queue", JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )
    op.create_index("idx_chat_sessions_thread", "chat_agent_sessions", ["surface", "channel_id", "thread_ref"])
    op.create_index("idx_chat_sessions_org_status", "chat_agent_sessions", ["org_id", "status"])

    op.create_table(
        "chat_channel_settings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("surface", sa.String(16), nullable=False),
        sa.Column("channel_id", sa.String(64), nullable=False),
        sa.Column("default_project_id", sa.Integer, nullable=True),
        sa.Column("default_model", sa.String(64), nullable=True),
        sa.Column("auto_analyze", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("summary_visibility", sa.String(16), nullable=False, server_default="full"),
        sa.Column("extra", JSONB, nullable=True),
        sa.UniqueConstraint("org_id", "surface", "channel_id", name="uq_chat_channel"),
    )

    op.create_table(
        "chat_user_prefs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("surface", sa.String(16), nullable=False),
        sa.Column("external_user_id", sa.String(64), nullable=False),
        sa.Column("default_project_id", sa.Integer, nullable=True),
        sa.Column("default_model", sa.String(64), nullable=True),
        sa.Column("summary_in_external", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.UniqueConstraint("org_id", "surface", "external_user_id", name="uq_chat_user_pref"),
    )

    op.create_table(
        "chat_routing_rules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("surface", sa.String(16), nullable=False),
        sa.Column("match_type", sa.String(16), nullable=False, server_default="keyword"),  # keyword|regex
        sa.Column("pattern", sa.String(255), nullable=False),
        sa.Column("target_project_id", sa.Integer, nullable=True),
        sa.Column("target_repo", sa.String(255), nullable=True),
        sa.Column("priority", sa.Integer, nullable=False, server_default="100"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
    )
    op.create_index("idx_routing_org_surface", "chat_routing_rules", ["org_id", "surface", "priority"])

    op.create_table(
        "bot_rules",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("org_id", sa.Integer, sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("scope", sa.String(16), nullable=False, server_default="repo"),  # team|repo|project
        sa.Column("repo", sa.String(255), nullable=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("scoped_paths", JSONB, nullable=True),
        sa.Column("source", sa.String(16), nullable=False, server_default="manual"),  # manual|learned|file
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("NOW()")),
    )
    op.create_index("idx_bot_rules_org_repo", "bot_rules", ["org_id", "repo", "enabled"])


def downgrade() -> None:
    for t in ("bot_rules", "chat_routing_rules", "chat_user_prefs", "chat_channel_settings", "chat_agent_sessions"):
        op.drop_table(t)
```

### 2.3 Models — new `backend/database/models/conversation_models.py`

Mirror the `Mapped`/`mapped_column` style of `pr_analysis_models.py`. One class per table above. Example:

```python
from __future__ import annotations
from datetime import datetime
from typing import Optional
from sqlalchemy import Boolean, Integer, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column
from database.models.base import Base


class ChatAgentSession(Base):
    __tablename__ = "chat_agent_sessions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    org_id: Mapped[int] = mapped_column(Integer, nullable=False)
    surface: Mapped[str] = mapped_column(String(16), nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    channel_id: Mapped[Optional[str]] = mapped_column(String(64))
    thread_ref: Mapped[Optional[str]] = mapped_column(String(128))
    trigger_ref: Mapped[Optional[str]] = mapped_column(String(128))
    status_ref: Mapped[Optional[str]] = mapped_column(String(128))
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="started", nullable=False)
    target_project_id: Mapped[Optional[int]] = mapped_column(Integer)
    target_repo: Mapped[Optional[str]] = mapped_column(String(255))
    target_pr_number: Mapped[Optional[int]] = mapped_column(Integer)
    owner_external_user: Mapped[Optional[str]] = mapped_column(String(64))
    follow_up_queue: Mapped[Optional[dict]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())
# ... ChatChannelSetting, ChatUserPref, ChatRoutingRule, BotRule — same pattern
```

### 2.4 Repositories — new `backend/database/repositories/conversation_repo.py`

Match `PluginConfigRepository` style (`__init__(self, session)`; methods open/flush via the passed session). Provide:

- `SessionRepo`: `create(...)`, `get_by_request_id`, `get_active_for_thread(surface, channel_id, thread_ref)`, `set_status`, `set_status_ref`, `enqueue_follow_up`, `list_active_for_user`.
- `ChannelSettingsRepo`: `get(org_id, surface, channel_id)`, `upsert(...)`.
- `UserPrefRepo`: `get(...)`, `upsert(...)`.
- `RoutingRuleRepo`: `list(org_id, surface)` ordered by priority.
- `BotRuleRepo`: `list(org_id, repo, enabled=True)`, `create`, `set_enabled`, `delete`.

### 2.5 Intents — new `backend/services/conversation/intents.py`

```python
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Action(str, Enum):
    ANALYZE = "analyze"      # run / re-run PR analysis
    ASK = "ask"              # Brain-backed, thread-aware Q&A
    EXPLAIN = "explain"      # explain a finding/verdict
    AUTOFIX = "autofix"      # run/apply/revert/toggle
    STATUS = "status"        # list my in-flight sessions
    READINESS = "readiness"
    COMPLIANCE = "compliance"
    REMEMBER = "remember"    # create a learned bot rule (github: ct remember)
    SETTINGS = "settings"
    HELP = "help"
    UNKNOWN = "unknown"


@dataclass
class Intent:
    action: Action
    surface: str                       # 'slack' | 'github'
    org_id: int
    actor: str                         # external user id / login
    text: str                          # cleaned text (mention stripped)
    options: dict = field(default_factory=dict)   # model, project, verbose, autopr, branch, autofix
    # targets
    repo: Optional[str] = None
    pr_number: Optional[int] = None
    finding_id: Optional[str] = None
    query: Optional[str] = None
    # context
    channel_id: Optional[str] = None
    thread_ref: Optional[str] = None
    trigger_ref: Optional[str] = None
    force_new: bool = False            # "@CT agent ..."


@dataclass
class ConversationResult:
    ok: bool
    ack_text: str = ""                 # fast ack shown immediately
    session_request_id: Optional[str] = None
    error: Optional[str] = None
```

### 2.6 Status reporter ABC — new `backend/services/conversation/status_reporter.py`

The contract that makes "messages feel like transitions and updates":

```python
from __future__ import annotations
from abc import ABC, abstractmethod
from enum import Enum


class Stage(str, Enum):
    QUEUED = "queued"
    STARTED = "started"
    FETCHING = "fetching"        # fetching PR diff / thread
    ANALYZING = "analyzing"
    COMPUTING = "computing"      # drift / readiness
    POSTING = "posting"
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StatusReporter(ABC):
    """Drives one live-updating surface element through Stage transitions."""

    @abstractmethod
    async def begin(self, session) -> str:
        """Create the live element (slack sticky msg + ⏳ reaction / gh check run + sticky comment).
        Returns the status_ref to persist on the session."""

    @abstractmethod
    async def transition(self, session, stage: Stage, *, text: str = "", payload: dict | None = None) -> None:
        """Update the live element in place (slack chat.update / gh check_run update)."""

    @abstractmethod
    async def finish(self, session, *, ok: bool, summary: str = "", url: str = "", payload: dict | None = None) -> None:
        """Terminal update + final reaction/conclusion."""
```

### 2.7 Session store — new `backend/services/conversation/session_store.py`

Thin async-friendly wrapper over `SessionRepo` (open `get_db_session()` per call, like the plugins do). Functions: `create_session`, `get_active_thread_session`, `set_stage`, `complete_session`, `queue_follow_up`, `list_user_sessions`.

**Phase 0 DoD:** migration applies and downgrades cleanly; models import; `python -c "import services.conversation.intents, services.conversation.status_reporter"` works; flags read from env; registry/test suite green.

---

## 3. Phase 1 — Slack interaction MVP

### 3.1 Parser — `backend/services/conversation/parser.py`

```python
import re
from services.conversation.intents import Action, Intent

_SLACK_MENTION = re.compile(r"<@[\w]+>")
_OPT = re.compile(r"\b(model|project|branch|autopr|autofix|verbose)=(\S+)")
_PR_URL = re.compile(r"github\.com/([^/]+/[^/]+)/pull/(\d+)")
_PR_HASH = re.compile(r"#(\d+)")

_SUBCMDS = {
    "review": Action.ANALYZE, "analyze": Action.ANALYZE, "ask": Action.ASK,
    "explain": Action.EXPLAIN, "autofix": Action.AUTOFIX, "status": Action.STATUS,
    "list": Action.STATUS, "readiness": Action.READINESS, "compliance": Action.COMPLIANCE,
    "remember": Action.REMEMBER, "settings": Action.SETTINGS, "help": Action.HELP,
}


def parse(raw_text: str, *, surface: str, org_id: int, actor: str, **ctx) -> Intent:
    text = _SLACK_MENTION.sub("", raw_text or "").strip()
    options = {k: v for k, v in _OPT.findall(text)}
    text_wo_opts = _OPT.sub("", text).strip()

    force_new = text_wo_opts.lower().startswith("agent ")
    if force_new:
        text_wo_opts = text_wo_opts[6:].strip()

    first = (text_wo_opts.split(" ", 1)[0] or "").lower()
    action = _SUBCMDS.get(first, Action.ASK)   # default: treat free text as ASK
    rest = text_wo_opts[len(first):].strip() if first in _SUBCMDS else text_wo_opts

    repo = pr = None
    m = _PR_URL.search(text)
    if m:
        repo, pr = m.group(1), int(m.group(2))
    elif (h := _PR_HASH.search(text)):
        pr = int(h.group(1))

    return Intent(
        action=action, surface=surface, org_id=org_id, actor=actor, text=text_wo_opts,
        options=options, repo=repo, pr_number=pr, query=rest or text_wo_opts,
        force_new=force_new, **ctx,
    )
```

Unit-test option precedence (inline overrides), PR URL vs `#123`, `agent` force-new, default-to-ASK.

### 3.2 Router — `backend/services/conversation/router.py`

```python
import uuid
from services.conversation.intents import Action, Intent, ConversationResult
from services.conversation import session_store

_ACK = {
    Action.ANALYZE: "On it — analyzing the PR. I'll update this thread.",
    Action.ASK: "Looking into it…",
    Action.AUTOFIX: "Working on AutoFix…",
    Action.READINESS: "Checking release readiness…",
    Action.COMPLIANCE: "Pulling compliance evidence…",
}


async def route(intent: Intent) -> ConversationResult:
    # Settings/help/status are cheap → handle inline (still via handler)
    if intent.action in (Action.HELP, Action.STATUS, Action.SETTINGS):
        from services.conversation.handlers import help as _h, status as _s, settings as _se
        handler = {"help": _h, "status": _s, "settings": _se}[intent.action.value]
        return await handler.handle(intent)

    req_id = uuid.uuid4().hex
    session_store.create_session(intent, request_id=req_id, kind=intent.action.value)

    from celery_app import celery
    celery.send_task(
        "tasks.conversation_tasks.handle_chat_command",
        args=[intent.surface, intent.org_id, _to_dict(intent), req_id],
        queue="conversation",
    )
    return ConversationResult(ok=True, ack_text=_ACK.get(intent.action, "On it…"), session_request_id=req_id)
```

`_to_dict` serializes Intent (dataclasses.asdict + enum→str). Add a `_from_dict` for the task.

### 3.3 Celery — `backend/tasks/conversation_tasks.py`

```python
import asyncio
from celery_app import celery
from services.conversation.intents import Action

TASK_HANDLE = "tasks.conversation_tasks.handle_chat_command"
TASK_ADVANCE = "tasks.conversation_tasks.advance_status"

_HANDLERS = {
    Action.ANALYZE: "analyze", Action.ASK: "ask", Action.AUTOFIX: "autofix",
    Action.EXPLAIN: "explain", Action.READINESS: "readiness",
    Action.COMPLIANCE: "compliance", Action.REMEMBER: "remember",
}

@celery.task(name=TASK_HANDLE, queue="conversation", acks_late=True, max_retries=2)
def handle_chat_command(surface: str, org_id: int, intent_dict: dict, request_id: str):
    from services.conversation.router import _from_dict
    import importlib
    intent = _from_dict(intent_dict)
    mod = importlib.import_module(f"services.conversation.handlers.{_HANDLERS[intent.action]}")
    return asyncio.run(mod.handle(intent, request_id=request_id))
```

Register the module + queue in `backend/celery_app.py` (`include=[...]` and `task_queues`/`task_routes`, mirroring the existing `analysis`/`webhooks` entries). Add worker queue `conversation` in `backend/tasks/worker_config.py`.

### 3.4 Slack status reporter — add to `backend/plugins/chat/slack/plugin.py` (or a slack-specific reporter module that uses the plugin)

Implement `SlackStatusReporter(StatusReporter)`. It needs the bot token (`plugin.get_stored_token(org_id)`), the triggering message ts (for reactions) and a sticky status message ts (for `chat.update`).

```python
# reactions.add / reactions.remove
await client.post(f"{SLACK_API}/reactions.add",
                  headers={"Authorization": f"Bearer {tok}"},
                  json={"channel": ch, "timestamp": trigger_ts, "name": "hourglass_flowing_sand"})

# begin(): post the sticky status message, persist its ts as status_ref
data = (await plugin.send_message(org_id, ch, "⏳ Starting…", thread_ts=thread_ts))  # returns slack resp
status_ts = data.get("ts")

# transition(): chat.update the same message
await client.post(f"{SLACK_API}/chat.update",
                  headers={"Authorization": f"Bearer {tok}"},
                  json={"channel": ch, "ts": status_ts, "text": text, "blocks": blocks})

# finish(): chat.update final + swap reaction ⏳ -> ✅/❌
```

Reuse `send_message` (already supports `thread_ts` + `blocks`). Build blocks with the existing Block Kit helpers where useful (`_fmt_pr_event`, `_fmt_security_alert`).

### 3.5 Wire Slack webhook → conversation — modify `handle_webhook` in `backend/plugins/chat/slack/plugin.py`

Today (around lines 1392–1456) it normalizes events and runs the brain bridge. Insert routing **before** the generic normalization, fast-acking:

```python
event = payload.get("event", {})
event_type = event.get("type", payload.get("type", "unknown"))

if get_settings().CONVO_SLACK and org_id:
    # 1) @mention → command
    if event_type == "app_mention":
        return await self._convo_dispatch(org_id, event, force_thread=True)
    # 2) thread reply that belongs to an active session → follow-up
    if event_type == "message" and event.get("thread_ts"):
        from services.conversation import session_store
        sess = session_store.get_active_thread_session("slack", event.get("channel"), event.get("thread_ts"))
        if sess and event.get("user") and not event.get("bot_id"):
            return await self._convo_followup(org_id, sess, event)
    # 3) reaction signals (optional feedback) — ignore for MVP
```

Add `_convo_dispatch`:

```python
async def _convo_dispatch(self, org_id, event, *, force_thread=False) -> dict:
    from services.conversation.parser import parse
    from services.conversation.router import route
    intent = parse(
        event.get("text", ""), surface="slack", org_id=org_id,
        actor=event.get("user", ""), channel_id=event.get("channel"),
        thread_ref=event.get("thread_ts") or event.get("ts"),
        trigger_ref=event.get("ts"),
    )
    result = await route(intent)
    # fast ack into the thread (Slack expects 200 within 3s; route already enqueued heavy work)
    await self.send_message(org_id, event.get("channel"), result.ack_text,
                            thread_ts=event.get("thread_ts") or event.get("ts"))
    return {"status": "processed", "_skip_persist": True}
```

> Keep the existing `/ask-brain` slash and AutoFix `block_actions` handling intact. The route already returns the dict from `handle_webhook`; `_skip_persist` prevents WebhookEvent rows.

### 3.6 Ask handler (thread-aware) — `backend/services/conversation/handlers/ask.py`

```python
async def handle(intent, *, request_id):
    from services.conversation.status_reporter import Stage
    from services.conversation.slack_reporter import SlackStatusReporter  # or shared factory
    reporter = SlackStatusReporter(org_id=intent.org_id)
    session = ...  # load by request_id
    await reporter.begin(session)
    await reporter.transition(session, Stage.FETCHING, text="Reading the thread…")

    thread = await _fetch_thread(intent)        # conversations.replies
    answer = await _compose_answer(intent, thread)  # Brain slack_qa + LiteLLM
    await reporter.finish(session, ok=True, summary=answer)
```

`_fetch_thread`: call `conversations.replies` with the bot token (paginate, cap ~50 msgs). `_compose_answer`: call `bridge_brain_api().post("/v1/context", {"strategy": "slack_qa"/"change_view", ...})` (reuse the pattern already in `_brain_ask_handler`), then pass retrieved atoms + thread to `ConversationLLM.complete(...)` for a natural reply. If `CONVO_ASK`/brain off → return retrieved bullets (graceful fallback identical to current `_brain_ask_handler`).

### 3.7 LLM gateway — `backend/services/conversation/llm_gateway.py`

Wrap LiteLLM exactly like AutoFix (`backend/project_analysis/Auto/llm/gateway.py`). Single `complete(system, messages, model=settings.CONVO_LLM_MODEL) -> str`. Keep it a pure function-style class so it can later be a LangGraph node. **No Claude SDK here.**

### 3.8 help / status / settings handlers

- `help.py`: returns the live command list as Block Kit (mirrors reference §2.3).
- `status.py`: `session_store.list_user_sessions(org_id, actor)` → compact list with `request_id`.
- `settings.py` (MVP): respond with current channel/user defaults; full modal in Phase 3.

**Phase 1 DoD:** in a dev workspace (`SLACK_DEV_MODE=true`), `@CT ask <q>` posts ⏳, updates the sticky message, ends ✅ with an answer; `@CT help` lists commands; follow-up in the thread is detected. Unit tests for parser; mocked-HTTP tests for reporter + dispatch.

---

## 4. Phase 2 — GitHub interaction MVP

### 4.1 Comment-command parsing — modify `handle_webhook` in `backend/plugins/version_control/github/plugin.py`

In the `issue_comment` branch (around lines 2182–2188) and a new `pull_request_review_comment` branch, detect commands and route. Because the heavy work belongs in Celery (consistent with PR analysis), enrich the normalized event metadata with a parsed intent and let `webhook_tasks` dispatch:

```python
elif event in ("issue_comment", "pull_request_review_comment"):
    issue = payload.get("issue") or payload.get("pull_request") or {}
    comment = payload.get("comment") or {}
    body = comment.get("body") or ""
    handle = get_settings().BOT_DISPLAY_HANDLE
    if action == "created" and (f"@{handle}" in body.lower() or body.strip().lower().startswith("ct ")):
        metadata["bot_command"] = body
        metadata["pr_number"] = issue.get("number")
        metadata["commenter"] = (comment.get("user") or {}).get("login", "")
        category, event_type = "bot_command", "bot_command.created"
```

### 4.2 Dispatch — modify `backend/tasks/webhook_tasks.py` `process_webhook_event`

Add a branch:

```python
elif category == "bot_command":
    _handle_bot_command(event_id, metadata)
```

`_handle_bot_command` resolves org_id (as other handlers do via `WebhookEvent`), parses with the shared parser (`surface="github"`, repo from `metadata["repo_full_name"]`, pr from `metadata["pr_number"]`), creates a session, and enqueues `tasks.conversation_tasks.handle_chat_command`.

### 4.3 GitHub check run helper — add to `backend/plugins/version_control/github/plugin.py`

```python
async def create_or_update_check_run(self, org_id, repo_full_name, head_sha, *,
                                     name="CognitivTrust", status="in_progress",
                                     conclusion=None, title="", summary="", check_run_id=None):
    """Create/patch a GitHub check run. Requires Checks: write (cloud App) or PAT checks scope (on-prem)."""
    token = await self._token_for_repo(org_id, repo_full_name)  # installation token (cloud) or PAT (on-prem)
    owner, repo = repo_full_name.split("/", 1)
    body = {"name": name, "head_sha": head_sha, "status": status,
            "output": {"title": title or name, "summary": summary[:65000]}}
    if conclusion:
        body["status"] = "completed"
        body["conclusion"] = conclusion   # success | neutral | failure
    url = f"{API_BASE}/repos/{owner}/{repo}/check-runs"
    method = "PATCH" if check_run_id else "POST"
    if check_run_id:
        url += f"/{check_run_id}"
    async with httpx.AsyncClient(timeout=20) as c:
        r = await c.request(method, url, headers=_headers(token), json=body)
    return r.json()
```

`_token_for_repo`: cloud → `_get_token_manager().get_installation_token(self._resolve_installation_for_repo(...))`; on-prem → `_load_secret_config(org_id)["pat"]` (see existing `ensure_credential_valid`). Conclusion mapping per reference §3.9: no findings→`success`; findings→`neutral`; findings + repo "fail on unresolved" (a `bot_rules`/channel-setting flag)→`failure`.

### 4.4 GitHub status reporter + sticky comment — `GitHubStatusReporter(StatusReporter)`

- `begin`: create check run (`status=in_progress`) AND upsert a sticky comment.
- `transition`: PATCH check run output + edit sticky comment.
- `finish`: complete check run with conclusion; final sticky comment with verdict + links.

Sticky comment = find an existing top-level comment containing a hidden marker `<!-- ct:session -->`, else create one. Use issues comments API: `GET/POST/PATCH /repos/{o}/{r}/issues/{pr}/comments`.

### 4.5 Wire PR analysis pipeline to emit transitions

In `backend/tasks/pr_analysis_tasks.py` `run_pr_analysis_pipeline`, when `GH_CHECK_RUNS` is on and there is a session/PR, call `advance_status` at the existing stage boundaries (baseline → diff fetch → analysis → Phase 3 → outputs). Keep all calls best-effort/try-except so analysis never fails because of a chat update (same defensive style as the brain bridge blocks).

**Phase 2 DoD:** commenting `ct review` on a sandbox PR creates a `CognitivTrust` check run that transitions in_progress→completed and a single sticky comment updated in place; `ct ask`/`ct help` reply as PR comments. Webhook tests assert dispatch + check-run calls (mocked HTTP).

---

## 5. Phase 3 — Settings & routing

- `routing.py`: implement the 5-signal resolver returning `(project_id, repo)`:
  1. explicit repo/PR in `intent`; 2. most recent `chat_agent_sessions` for actor; 3. `chat_routing_rules` (keyword/regex by priority); 4. `chat_channel_settings.default_project_id`; 5. `chat_user_prefs.default_project_id`. Fall back to `_resolve_project_for_webhook` logic used in `webhook_tasks.py`.
- Slack settings modal: handle `@CT settings` → `views.open` (Slack `views.open` API) → on `view_submission` (already routed to `handle_webhook` as an interactive payload) persist via `ChannelSettingsRepo`/`UserPrefRepo`. Add a `view_submission` branch alongside the existing `block_actions` branch.
- GitHub: settings via admin API (Phase 5) + `ct` options inline; no modal.

**DoD:** routing unit tests for all 5 signals + tie-breaks; modal round-trips and persists; analyze handler uses resolved project.

---

## 6. Phase 4 — AutoFix from conversation

- `autofix.py` handler maps subcommands to existing tasks: `apply` → `TASK_APPLY_TIER2_AUTOFIX`; `revert` → `TASK_REVERT_AUTOFIX_MERGES`; `run` → `TASK_RUN_AUTOFIX_STANDALONE`; `on/off` → toggle stored on session/`bot_rules` (per-PR). Reuse the interactive Block Kit + dedup (`slack_action_seen`) already in the Slack plugin.
- GitHub: `ct autofix apply|revert|on|off` posts results to the sticky comment and adds a separate `CognitivTrust AutoFix` check (`success`/`neutral`).
- Enforce the max-attempts cap (mirror reference §3.8 "max 3 attempts" for commit-to-existing-branch) using a counter on the session.

**DoD:** apply/revert/toggle work from both surfaces; attempt cap enforced; revert window honored (existing `_REVERT_TTL_HOURS`).

---

## 7. Phase 5 — Rules system + Admin API

- `rules.py`:
  - `load_project_rules(repo, changed_paths)` → read `.cognitivtrust/RULES.md` at root + hierarchically up from changed files (use the GitHub content API already in the plugin: `get_file_content`). Cache per (repo, sha).
  - `load_db_rules(org_id, repo)` → `BotRuleRepo.list(...)` merged by scope (team→repo→project) per reference §3.6.
  - `assemble_rules_prompt(...)` → text block injected into the PR analysis agent prompt in `backend/project_analysis/pr_orchestrator_agent.py`.
- `ct remember <fact>` → `BotRuleRepo.create(source="learned")`.
- Admin API — `backend/api/v1/routes/bot_admin.py` (Bearer `BOT_ADMIN_API_KEY`, rate-limited; mount under `/v1` like other routers):
  - `POST /bot/repo/update {repoUrl, enabled}`; `GET /bot/repos`; `POST /bot/user/update {username, allow}`; `GET/POST/DELETE /bot/rules`.
  - Reuse the rate-limit pattern in `backend/services/rate_limit_service.py`.

**DoD:** project + DB rules appear in the analysis prompt (assert via prompt-builder unit test); admin endpoints CRUD with auth + rate limit; `ct remember` persists.

---

## 8. Phase 6 — Brain / Ask / readiness / compliance depth

- Promote the ask flow into a small graph-shaped pipeline (retrieve → compose → format) in `ask.py`, all via `ConversationLLM` (LiteLLM) so it lifts cleanly into LangGraph when the migration lands. No Claude SDK.
- `readiness.py`: combine Phase 3 recommendation (existing) with Brain `readiness_band` (`/v1/context` `change_view`/readiness); render ready/warn/blocked.
- `compliance.py`: proxy `/v1/compliance/ask` (platform route already exists) and attach an evidence/export link.
- Optionally expose a thin platform `POST /v1/ask` that the Slack/GitHub handlers call (this is the "Ask API" the team is building) so the surface code has one stable internal endpoint.

**DoD:** ask/readiness/compliance return correct content when brain flags on; graceful fallback when off.

---

## 9. Phase 7 — On-prem parity, hardening, rollout

- Slack on-prem: update the manifest in `get_setup_assets` (lines ~882–936) to add bot events `app_mention`, scopes `app_mentions:read,reactions:read,reactions:write,files:write`, and keep `interactivity` enabled. Bump a manifest version string.
- GitHub on-prem (PAT): document required PAT permissions incl. **Checks: write**; comment commands + check runs flow over the per-org webhook route `/v1/plugins/github/webhooks/{org_id}`.
- Hardening: idempotency (dedup by Slack `event_id` / GitHub `x-github-delivery`), rate limits, prompt-injection guards (never execute thread/PR text; rules are guidance only), structured logging with `request_id`.
- Rollout: enable flags per-org (cloud) starting with internal org; document a kill switch (`CONVO_ENABLED=false`).

---

## 10. App setup actions YOU must perform (not code)

### 10.1 Slack — Cloud (platform-managed app at api.slack.com/apps → your CT app)
1. **OAuth & Permissions → Bot Token Scopes:** add `app_mentions:read`, `reactions:read`, `reactions:write`, `files:write` (keep existing `chat:write`, `chat:write.public`, `channels:read`, `channels:join`, `channels:history`, `groups:history`, `groups:read`, `im:*`, `mpim:*`, `users:read`, `users:read.email`, `commands`).
2. **Event Subscriptions → Subscribe to bot events:** add `app_mention` (keep `message.channels`, `message.groups`, `message.im`, `message.mpim`). Request URL stays `…/v1/plugins/slack/webhooks`.
3. **Interactivity & Shortcuts:** ensure enabled; Request URL = same webhook endpoint (needed for the settings modal `view_submission` + AutoFix buttons).
4. Reinstall the app to the workspace to grant new scopes (existing installs must re-consent). Update `SLACK_BOT_SCOPES` env to match so the OAuth install URL requests them.

### 10.2 Slack — On-prem (customer creates their own app from our manifest)
1. Customer goes to api.slack.com/apps → Create New App → **From manifest**, pastes the manifest we now generate (includes app_mention + reactions). Our wizard already surfaces this via `get_setup_assets`.
2. Customer pastes Client ID / Client Secret / Signing Secret into the CT wizard (existing `credentials` step), then runs **Install to workspace**.
3. If upgrading an existing on-prem app: edit its manifest in Slack to add the new events/scopes, then reinstall.

### 10.3 GitHub — Cloud (your CT GitHub App settings)
1. **Permissions → Repository:** set **Checks: Read & write** (currently read-only). Keep Contents, Pull requests, Issues, Webhooks/metadata.
2. **Subscribe to events:** add **Issue comment** and **Pull request review comment** (keep Pull request, Push, Check run/suite, etc.).
3. Save → GitHub will prompt installed orgs to **review & accept** the new permission. Communicate this to customers.

### 10.4 GitHub — On-prem (PAT)
1. Fine-grained PAT permissions: Contents (read), Pull requests (read/write), **Checks (write)**, Webhooks (read/write), Org members (read).
2. Ensure the repo webhook (created by `register_repo_webhook`) subscribes to issue_comment + pull_request events; verify the per-org webhook URL is reachable from the GHES/GitHub instance.

---

## 11. Env var reference — add to `.env.example` (and `.env`)

```bash
# Smart apps / conversation layer
CONVO_ENABLED=false
CONVO_SLACK=false
CONVO_GITHUB=false
CONVO_ASK=false
GH_CHECK_RUNS=false
CONVO_LLM_MODEL=claude-4.5-sonnet
BOT_DISPLAY_HANDLE=cognitivtrust
BOT_ADMIN_API_KEY=            # for /v1/bot admin endpoints

# Slack scopes now include app_mention + reactions + files:write
SLACK_BOT_SCOPES=chat:write,chat:write.public,channels:read,channels:join,channels:history,groups:history,groups:read,im:history,im:read,im:write,mpim:history,mpim:read,users:read,users:read.email,commands,app_mentions:read,reactions:read,reactions:write,files:write
```

---

## 12. Doc updates (which files, what to add)

- `docs/features/integrations/slack/setup.md` — new "Smart commands" section (@mention commands, options, reactions, settings, follow-ups); cloud scope upgrade steps; on-prem manifest upgrade.
- `docs/features/integrations/slack/troubleshooting.md` — "bot doesn't respond to @mention" (scopes/events), "no ⏳ reaction" (reactions:write), 3s-ack notes.
- `docs/features/integrations/github/setup.md` — comment commands (`ct review`, `ct ask`, `ct autofix`, `ct remember`), the `CognitivTrust` check run + branch protection, sticky comment behavior, required Checks: write permission.
- `docs/features/integrations/github/troubleshooting.md` — check run not appearing (permission/event), command not recognized (handle/prefix).
- `docs/development/environment-variables.md` — document the new env vars (§11).
- `docs/development/testing.md` — how to run the new conversation test suites + smoke matrix.
- `docs/brain/user-guide.md` — `ask`/readiness/compliance now reachable from Slack/GitHub.
- NEW `docs/features/smart-apps/rules.md` — `.cognitivtrust/RULES.md` format + learned/manual rules + admin API.

---

## 13. Test plan (files + what each asserts)

- `backend/tests/services/conversation/test_parser.py` — subcommands, option precedence, PR URL vs `#`, `agent` force-new, default→ASK.
- `backend/tests/services/conversation/test_routing.py` — each of the 5 signals + priority tie-breaks.
- `backend/tests/services/conversation/test_status_reporter.py` — Slack reporter posts ⏳ + sticky + chat.update + ✅ (mock httpx); GitHub reporter creates/patches check run + sticky comment.
- `backend/tests/services/conversation/test_session_store.py` — create/active-thread/follow-up/list.
- Extend `backend/tests/plugins/test_slack_plugin.py` — app_mention → dispatch (enqueue asserted), follow-up detection, settings `view_submission` persists.
- Extend `backend/tests/test_github_app_webhook.py` — `issue_comment` with `ct review` → `bot_command` category + Celery enqueue; check-run conclusion mapping.
- `backend/tests/api/test_bot_admin.py` — auth (Bearer), rate limit, repo enable/disable, rule CRUD.
- `backend/tests/integration/test_conversation_flow.py` — recorded webhook payload → route (TestClient) → eager Celery → mocked Slack/GitHub HTTP → asserts transitions + DB rows.
- Smoke (manual, documented checklist): Slack `@CT ask`/`review`/`autofix`/`help`/`settings`; GitHub `ct review` + check run + sticky comment; on-prem PAT + BYO manifest. Run with `pytest -q backend/tests/services/conversation backend/tests/plugins backend/tests/api`.

---

## 14. Parallel subagent execution briefs (claude-4.6-sonnet-medium-thinking)

Run in **waves**. Define contracts in Wave 1; fan out in Wave 2–3. Each brief: give the agent ONLY the listed files + this spec section, tell it to stub external calls and add unit tests, and "do not modify files outside your scope".

- **Wave 1 (sequential — contracts):**
  - Agent A — Data layer: create `041_conversation_layer.py`, `conversation_models.py`, `conversation_repo.py`, `session_store.py`. Deliver passing migration up/down + repo unit tests. (Spec §2.2–2.4, §2.7)
  - Agent B — Core logic: `intents.py`, `parser.py`, `status_reporter.py` (ABC only), `llm_gateway.py`, `help.py`. Pure logic + heavy parser tests. (Spec §2.5–2.6, §3.1, §3.7)
- **Wave 2 (parallel — against Wave-1 contracts):**
  - Agent C — Slack adapter: `router.py`, `conversation_tasks.py`, Slack reporter, `handle_webhook` wiring, `ask.py`/`status.py`/`settings.py`(MVP). (Spec §3.2–3.6, §3.8)
  - Agent D — GitHub adapter: comment parsing in plugin, `webhook_tasks` `bot_command` branch, `create_or_update_check_run`, GitHub reporter + sticky comment. (Spec §4)
  - Agent E — Capability handlers wiring: `analyze.py`, `autofix.py`, `explain.py`, `readiness.py`, `compliance.py` against existing services. (Spec §6, parts of §4–§5)
- **Wave 3 (parallel):**
  - Agent F — Settings + routing: `routing.py`, settings modal `view_submission`, channel/user persistence. (Spec §5)
  - Agent G — Rules + Admin API: `rules.py`, prompt injection into `pr_orchestrator_agent.py`, `bot_admin.py`. (Spec §7)
- **Continuous:** Agent H — tests + docs (Spec §12–§13), runs full suite + smoke after each wave.

**Coordinator (you/me) responsibilities between waves:** run `alembic upgrade head` + full test suite, resolve cross-package integration, keep each agent's context small by handing it only its files + the relevant spec section. Do not let agents read the whole backend.

---

## 15. Definition of Done (program-level)

- All phases flag-gated; `CONVO_ENABLED=false` fully restores current behavior.
- Cloud + on-prem both verified for Slack and GitHub.
- Unit + integration green; smoke matrix executed; docs updated; env vars documented; app setup actions (§10) completed in the real Slack/GitHub app configs.
