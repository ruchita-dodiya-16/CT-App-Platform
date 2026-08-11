"""Extract structured references from Slack message text.

Detects: GitHub PR URLs, PR/MR numbers, branch names, commit SHAs,
file paths, repo references, and ticket/issue IDs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class SlackReferences:
    """All structured references found in a Slack message."""

    pr_urls: list[dict[str, str]] = field(default_factory=list)
    pr_numbers: list[int] = field(default_factory=list)
    repos: list[str] = field(default_factory=list)
    branches: list[str] = field(default_factory=list)
    commit_shas: list[str] = field(default_factory=list)
    file_paths: list[str] = field(default_factory=list)
    tickets: list[str] = field(default_factory=list)

    @property
    def has_any(self) -> bool:
        return bool(
            self.pr_urls
            or self.pr_numbers
            or self.repos
            or self.branches
            or self.commit_shas
            or self.file_paths
            or self.tickets
        )

    def to_dict(self) -> dict[str, Any]:
        d: dict[str, Any] = {}
        if self.pr_urls:
            d["pr_urls"] = self.pr_urls
        if self.pr_numbers:
            d["pr_numbers"] = self.pr_numbers
        if self.repos:
            d["repos"] = self.repos
        if self.branches:
            d["branches"] = self.branches
        if self.commit_shas:
            d["commit_shas"] = self.commit_shas
        if self.file_paths:
            d["file_paths"] = self.file_paths
        if self.tickets:
            d["tickets"] = self.tickets
        return d


# GitHub / ADO PR URLs
_GH_PR_URL_RE = re.compile(
    r"https?://(?:www\.)?github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)/pull/(\d+)",
    re.IGNORECASE,
)
_ADO_PR_URL_RE = re.compile(
    r"https?://dev\.azure\.com/([^/]+)/([^/]+)/_git/([^/]+)/pullrequest/(\d+)",
    re.IGNORECASE,
)

# PR / MR number references: #42, PR-42, PR #42, PR#42, MR-42, MR !42
_PR_NUM_RE = re.compile(
    r"(?:PR|pull\s*request)\s*[#\- ]?\s*(\d{1,6})"
    r"|(?:MR)\s*[#!\- ]?\s*(\d{1,6})",
    re.IGNORECASE,
)
# Bare #42 preceded by context words
_BARE_HASH_RE = re.compile(
    r"(?:review|check|merge|approve|look\s+at|fix(?:ed)?|close[sd]?|refer(?:s|ence)?|see)\s+#(\d{1,6})\b",
    re.IGNORECASE,
)

# Repo references: org/repo (but not file paths with deeper nesting)
_REPO_REF_RE = re.compile(
    r"(?:^|(?<=\s))([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)(?=\s|$|[.,;!?)])",
)

# Branch names — common patterns
_BRANCH_PATTERNS = re.compile(
    r"(?:^|(?<=\s))("
    r"(?:feature|feat|fix|hotfix|bugfix|release|chore|refactor|test|ci|build|deps|dependabot|improvement|perf|docs|style)"
    r"/[A-Za-z0-9._/-]{2,80}"
    r"|(?:main|master|develop|staging|production)"
    r"|[A-Z]{2,8}-\d{1,6}[-_][A-Za-z0-9._-]{2,60}"  # JIRA-123-description
    r")(?=\s|$|[.,;!?)])",
    re.IGNORECASE,
)
# Explicit branch mentions: "branch X", "my branch X", "pushed to X"
_BRANCH_CONTEXT_RE = re.compile(
    r"(?:(?:my|this|the|on|to)\s+)?branch\s+[`\"']?([A-Za-z0-9._/\-]{3,80})[`\"']?"
    r"|pushed\s+to\s+[`\"']?([A-Za-z0-9._/\-]{3,80})[`\"']?"
    r"|merge\s+(?:on|to|into)\s+[`\"']?([A-Za-z0-9._/\-]{3,80})[`\"']?",
    re.IGNORECASE,
)
# Camel/snake case tokens that look like branch names (e.g. Autofix_D2J)
_BRANCH_TOKEN_RE = re.compile(
    r"(?:^|(?<=\s))[`\"']?([A-Za-z][A-Za-z0-9]*(?:[_-][A-Za-z0-9]+){1,10})[`\"']?(?=\s|$|[.,;!?)])",
)

# Commit SHAs — 7-40 hex chars, often preceded by context
_COMMIT_SHA_RE = re.compile(
    r"(?:commit|sha|rev(?:ision)?|cherry.?pick)\s+[`\"']?([0-9a-f]{7,40})[`\"']?"
    r"|(?:^|(?<=\s))[`\"']?([0-9a-f]{7,40})[`\"']?(?=\s|$|[.,;!?)])",
    re.IGNORECASE,
)

# File paths — starts with word char, has at least one / and ends with extension
_FILE_PATH_RE = re.compile(
    r"(?:^|(?<=\s))[`\"']?(\w[\w./\-]*\.\w{1,10})[`\"']?(?=\s|$|[.,;!?)])",
)
# Paths without extension but with directory separators
_DIR_PATH_RE = re.compile(
    r"(?:^|(?<=\s))[`\"']?((?:src|app|lib|backend|frontend|tests?|pkg|cmd|internal|api|services?|components?|utils?)"
    r"/[A-Za-z0-9._/\-]{2,120})[`\"']?(?=\s|$|[.,;!?)])",
    re.IGNORECASE,
)

# Ticket / issue references: PROJ-123, JIRA-456
_TICKET_RE = re.compile(
    r"(?:^|(?<=\s))([A-Z]{2,10}-\d{1,6})(?=\s|$|[.,;!?)])",
)

# Words that should NOT be treated as branch tokens
_STOP_WORDS = frozenset({
    "the", "this", "that", "with", "from", "into", "have", "been",
    "will", "would", "could", "should", "about", "after", "before",
    "check_out", "look_at", "sign_in", "sign_up", "log_in", "log_out",
})


def extract_references(text: str) -> SlackReferences:
    """Parse a Slack message and return all detected references."""
    if not text:
        return SlackReferences()

    refs = SlackReferences()

    # --- PR URLs (highest confidence) ---
    for m in _GH_PR_URL_RE.finditer(text):
        refs.pr_urls.append({"repo": m.group(1), "pr_number": m.group(2)})
        refs.repos.append(m.group(1))
        refs.pr_numbers.append(int(m.group(2)))

    for m in _ADO_PR_URL_RE.finditer(text):
        repo = f"{m.group(1)}/{m.group(2)}/{m.group(3)}"
        refs.pr_urls.append({"repo": repo, "pr_number": m.group(4)})
        refs.pr_numbers.append(int(m.group(4)))

    # --- PR number references ---
    for m in _PR_NUM_RE.finditer(text):
        n = int(m.group(1) or m.group(2))
        if n not in refs.pr_numbers:
            refs.pr_numbers.append(n)

    for m in _BARE_HASH_RE.finditer(text):
        n = int(m.group(1))
        if n not in refs.pr_numbers:
            refs.pr_numbers.append(n)

    # --- Repo references ---
    _branch_prefixes = frozenset({
        "feature", "feat", "fix", "hotfix", "bugfix", "release", "chore",
        "refactor", "test", "ci", "build", "deps", "dependabot",
        "improvement", "perf", "docs", "style",
    })
    for m in _REPO_REF_RE.finditer(text):
        candidate = m.group(1)
        if "/" in candidate and candidate not in refs.repos:
            parts = candidate.split("/")
            if (
                len(parts) == 2
                and parts[0].lower() not in _branch_prefixes
                and not candidate.endswith(tuple(".py .ts .js .go .rs .java .md .yml .yaml .json".split()))
            ):
                refs.repos.append(candidate)

    # --- Branch names ---
    for m in _BRANCH_PATTERNS.finditer(text):
        b = m.group(1)
        if b not in refs.branches:
            refs.branches.append(b)

    for m in _BRANCH_CONTEXT_RE.finditer(text):
        b = m.group(1) or m.group(2) or m.group(3)
        if b and b not in refs.branches:
            refs.branches.append(b)

    for m in _BRANCH_TOKEN_RE.finditer(text):
        token = m.group(1)
        if (
            token.lower() not in _STOP_WORDS
            and token not in refs.branches
            and ("_" in token or "-" in token)
            and len(token) >= 4
            and not token.startswith("http")
            and not _TICKET_RE.fullmatch(token)
        ):
            refs.branches.append(token)

    # --- Commit SHAs ---
    for m in _COMMIT_SHA_RE.finditer(text):
        sha = m.group(1) or m.group(2)
        if sha and sha not in refs.commit_shas and not sha.isdigit():
            refs.commit_shas.append(sha)

    # --- File paths ---
    for m in _FILE_PATH_RE.finditer(text):
        p = m.group(1)
        if "/" in p and p not in refs.file_paths:
            refs.file_paths.append(p)

    for m in _DIR_PATH_RE.finditer(text):
        p = m.group(1)
        if p not in refs.file_paths:
            refs.file_paths.append(p)

    # --- Tickets (standalone and embedded in branches) ---
    for m in _TICKET_RE.finditer(text):
        t = m.group(1)
        if t not in refs.tickets:
            refs.tickets.append(t)
    _EMBEDDED_TICKET = re.compile(r"([A-Z]{2,10}-\d{1,6})")
    for branch in refs.branches:
        for m in _EMBEDDED_TICKET.finditer(branch):
            t = m.group(1)
            if t not in refs.tickets:
                refs.tickets.append(t)

    # Deduplicate
    refs.pr_numbers = list(dict.fromkeys(refs.pr_numbers))
    refs.repos = list(dict.fromkeys(refs.repos))
    refs.branches = list(dict.fromkeys(refs.branches))

    return refs
