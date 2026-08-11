from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from brain_api.schemas import BrainIngestEnvelope


@dataclass(frozen=True)
class ExtractedArtifact:
    extractor_key: str
    artifact_type: str
    subject: dict[str, Any]
    summary: str
    graph_targets: list[dict[str, Any]]
    context_hints: dict[str, Any]
    analysis_inputs: dict[str, Any]
    metadata: dict[str, Any]
    raw_payload: dict[str, Any] | None

    def to_dict(self, envelope: BrainIngestEnvelope) -> dict[str, Any]:
        return {
            "artifact_id": envelope.idempotency_key,
            "org_id": envelope.org_id,
            "producer": envelope.producer,
            "source": envelope.event.source,
            "category": envelope.event.category,
            "event_type": envelope.event.event_type,
            "external_id": envelope.event.external_id,
            "occurred_at": envelope.event.occurred_at.isoformat(),
            "traceparent": envelope.traceparent,
            "extractor_key": self.extractor_key,
            "artifact_type": self.artifact_type,
            "subject": self.subject,
            "summary": self.summary,
            "graph_targets": self.graph_targets,
            "context_hints": self.context_hints,
            "analysis_inputs": self.analysis_inputs,
            "metadata": self.metadata,
            "raw_payload": self.raw_payload,
        }


class EnvelopeExtractor(Protocol):
    extractor_key: str
    artifact_type: str

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact: ...


def _graph_target(kind: str, key: str, value: Any) -> dict[str, Any]:
    return {"kind": kind, "key": key, "value": value}


def _repo_name(metadata: dict[str, Any]) -> str | None:
    return metadata.get("repo_full_name") or metadata.get("repository") or metadata.get("repo")


def _pr_summary(metadata: dict[str, Any], external_id: str) -> str:
    title = metadata.get("pr_title") or metadata.get("title")
    repo = _repo_name(metadata) or "unknown repo"
    if title:
        return f"Pull request #{external_id} in {repo}: {title}"
    return f"Pull request #{external_id} in {repo}"


class GitHubPullRequestExtractor:
    extractor_key = "github_extractor"
    artifact_type = "scm.pull_request"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        repo = _repo_name(metadata)
        pr_number = metadata.get("pr_number") or envelope.event.external_id
        summary = _pr_summary(metadata, str(pr_number))
        graph_targets = [_graph_target("organization", "org_id", envelope.org_id)]
        if repo:
            graph_targets.append(_graph_target("repository", "full_name", repo))
        graph_targets.append(_graph_target("pull_request", "number", pr_number))
        head_sha = metadata.get("head_sha") or metadata.get("sha")
        if head_sha:
            graph_targets.append(_graph_target("commit", "sha", head_sha))
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={
                "repo_full_name": repo,
                "pr_number": pr_number,
                "target_branch": metadata.get("target_branch"),
                "head_sha": head_sha,
                "url": metadata.get("pr_url"),
            },
            summary=summary,
            graph_targets=graph_targets,
            context_hints={
                "bundle_type": "pr_review",
                "repo_full_name": repo,
                "pr_number": pr_number,
            },
            analysis_inputs={
                "title": metadata.get("pr_title") or metadata.get("title"),
                "author": metadata.get("pr_author") or metadata.get("user"),
                "base_branch": metadata.get("target_branch"),
                "head_sha": head_sha,
            },
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


class GitHubCommitExtractor:
    extractor_key = "github_extractor"
    artifact_type = "scm.commit"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        repo = _repo_name(metadata)
        sha = metadata.get("after") or metadata.get("sha") or envelope.event.external_id
        ref = metadata.get("ref")
        graph_targets = [_graph_target("organization", "org_id", envelope.org_id)]
        if repo:
            graph_targets.append(_graph_target("repository", "full_name", repo))
        graph_targets.append(_graph_target("commit", "sha", sha))
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={"repo_full_name": repo, "sha": sha, "ref": ref},
            summary=f"Commit {sha} pushed to {ref or 'unknown ref'} in {repo or 'unknown repo'}",
            graph_targets=graph_targets,
            context_hints={"bundle_type": "change_view", "repo_full_name": repo, "ref": ref},
            analysis_inputs={"sha": sha, "ref": ref, "compare_url": metadata.get("compare_url")},
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


class AzurePullRequestExtractor(GitHubPullRequestExtractor):
    extractor_key = "azure_devops_extractor"


class AzureCommitExtractor(GitHubCommitExtractor):
    extractor_key = "azure_devops_extractor"


class SlackMessageExtractor:
    extractor_key = "slack_extractor"
    artifact_type = "chat.message"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        channel = metadata.get("channel") or metadata.get("channel_id")
        user = metadata.get("user") or metadata.get("sender")
        text = metadata.get("text") or metadata.get("message_text") or ""
        graph_targets = [_graph_target("organization", "org_id", envelope.org_id)]
        if channel:
            graph_targets.append(_graph_target("channel", "id", channel))
        if user:
            graph_targets.append(_graph_target("person", "provider_id", user))
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={"channel": channel, "user": user, "thread_ts": metadata.get("thread_ts")},
            summary=(text[:240] if text else f"Message event in {channel or 'unknown channel'}"),
            graph_targets=graph_targets,
            context_hints={"bundle_type": "slack_qa", "channel": channel, "thread_ts": metadata.get("thread_ts")},
            analysis_inputs={"text": text, "attachments": metadata.get("attachments")},
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


class IDEActivityExtractor:
    extractor_key = "ide_extractor"
    artifact_type = "ide.activity"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        repo = _repo_name(metadata)
        session_id = metadata.get("session_id") or envelope.event.external_id
        active_file = metadata.get("file_path") or metadata.get("active_file")
        graph_targets = [_graph_target("organization", "org_id", envelope.org_id)]
        graph_targets.append(_graph_target("ide_session", "id", session_id))
        if repo:
            graph_targets.append(_graph_target("repository", "full_name", repo))
        if active_file:
            graph_targets.append(_graph_target("file", "path", active_file))
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={"session_id": session_id, "repo_full_name": repo, "active_file": active_file},
            summary=f"IDE activity from session {session_id}",
            graph_targets=graph_targets,
            context_hints={"bundle_type": "ide_guidance", "repo_full_name": repo, "active_file": active_file},
            analysis_inputs={"cursor_position": metadata.get("cursor_position"), "language": metadata.get("language")},
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


class TicketIngestExtractor:
    extractor_key = "ticket_extractor"
    artifact_type = "work.ticket"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        ticket_id = metadata.get("identifier") or metadata.get("key") or envelope.event.external_id
        title = metadata.get("title") or metadata.get("summary") or ticket_id
        graph_targets = [_graph_target("organization", "org_id", envelope.org_id)]
        if ticket_id:
            graph_targets.append(_graph_target("ticket", "external_id", ticket_id))
        team_id = metadata.get("team_id") or metadata.get("project_key")
        if team_id:
            graph_targets.append(_graph_target("work_scope", "id", team_id))
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={
                "source": envelope.event.source,
                "external_id": ticket_id,
                "title": title,
                "status": metadata.get("status"),
                "url": metadata.get("url"),
            },
            summary=f"{envelope.event.source} ticket {ticket_id}: {title}",
            graph_targets=graph_targets,
            context_hints={"bundle_type": "work", "ticket_id": ticket_id},
            analysis_inputs={
                "title": title,
                "status": metadata.get("status"),
                "assignee": metadata.get("assignee"),
                "team_id": team_id,
            },
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


class DocsIngestExtractor:
    extractor_key = "docs_extractor"
    artifact_type = "knowledge.document"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        page_id = metadata.get("page_id") or metadata.get("entity_id") or envelope.event.external_id
        title = metadata.get("title") or page_id
        graph_targets = [_graph_target("organization", "org_id", envelope.org_id)]
        if page_id:
            graph_targets.append(_graph_target("document", "external_id", page_id))
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={
                "source": envelope.event.source,
                "external_id": page_id,
                "title": title,
                "url": metadata.get("url") or metadata.get("entity_url"),
            },
            summary=f"{envelope.event.source} document {page_id}: {title}",
            graph_targets=graph_targets,
            context_hints={"bundle_type": "history", "document_id": page_id},
            analysis_inputs={
                "title": title,
                "url": metadata.get("url") or metadata.get("entity_url"),
                "author_id": metadata.get("author_id") or metadata.get("actor"),
            },
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


class GenericIntegrationExtractor:
    extractor_key = "generic_connector"
    artifact_type = "integration.event"

    def extract(self, envelope: BrainIngestEnvelope) -> ExtractedArtifact:
        metadata = dict(envelope.event.metadata or {})
        graph_targets = [
            _graph_target("organization", "org_id", envelope.org_id),
            _graph_target("integration_event", "external_id", envelope.event.external_id),
        ]
        return ExtractedArtifact(
            extractor_key=self.extractor_key,
            artifact_type=self.artifact_type,
            subject={
                "source": envelope.event.source,
                "category": envelope.event.category,
                "event_type": envelope.event.event_type,
            },
            summary=f"{envelope.event.source}:{envelope.event.category}:{envelope.event.event_type}",
            graph_targets=graph_targets,
            context_hints={"bundle_type": "change_view", "source": envelope.event.source},
            analysis_inputs={"metadata_keys": sorted(metadata.keys())},
            metadata=metadata,
            raw_payload=envelope.event.raw_payload,
        )


_EXTRACTORS: dict[tuple[str, str], EnvelopeExtractor] = {
    ("github", "pull_request"): GitHubPullRequestExtractor(),
    ("github", "commit"): GitHubCommitExtractor(),
    ("azure_devops", "pull_request"): AzurePullRequestExtractor(),
    ("azure_devops", "commit"): AzureCommitExtractor(),
    ("slack", "message"): SlackMessageExtractor(),
    ("cursor", "ide"): IDEActivityExtractor(),
    ("claude", "ide"): IDEActivityExtractor(),
    ("linear", "ticket"): TicketIngestExtractor(),
    ("linear", "sprint"): TicketIngestExtractor(),
    ("jira", "ticket"): TicketIngestExtractor(),
    ("jira", "sprint"): TicketIngestExtractor(),
    ("atlassian_forge_jira", "ticket"): TicketIngestExtractor(),
    ("atlassian_forge_jira", "sprint"): TicketIngestExtractor(),
    ("notion", "page"): DocsIngestExtractor(),
    ("confluence", "page"): DocsIngestExtractor(),
    ("atlassian_forge_confluence", "page"): DocsIngestExtractor(),
}

_GENERIC_EXTRACTOR = GenericIntegrationExtractor()


def resolve_extractor(envelope: BrainIngestEnvelope) -> EnvelopeExtractor:
    return _EXTRACTORS.get((envelope.event.source, envelope.event.category), _GENERIC_EXTRACTOR)
