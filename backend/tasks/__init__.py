"""
Background tasks for Celery workers.

Modules:
- notification_tasks: Slack / Teams / email delivery
- webhook_tasks: Process incoming GitHub, Jira, Slack webhooks
- pr_analysis_tasks: PR analysis pipeline (webhook → analysis → Phase 3 → outputs)
- integration_tasks: Periodic sync + cleanup
- governance_tasks: Trace buffer flushing
"""

from tasks.governance_tasks import flush_trace_buffer
from tasks.integration_tasks import (
    cleanup_expired_ide_tokens,
    sync_all_integrations,
)
from tasks.notification_tasks import send_slack_message, send_test_notification
from tasks.pr_analysis_tasks import (
    handle_pr_closed,
    handle_pr_merged,
    run_baseline_analysis,
    run_pr_analysis_pipeline,
)
from tasks.webhook_tasks import (
    process_azure_devops_webhook,
    process_github_webhook,
    process_jira_webhook,
    process_slack_webhook,
    process_webhook_event,
)

__all__ = [
    "send_test_notification",
    "send_slack_message",
    "process_github_webhook",
    "process_slack_webhook",
    "process_jira_webhook",
    "process_azure_devops_webhook",
    "process_webhook_event",
    "run_pr_analysis_pipeline",
    "run_baseline_analysis",
    "handle_pr_merged",
    "handle_pr_closed",
    "cleanup_expired_ide_tokens",
    "sync_all_integrations",
    "flush_trace_buffer",
]
