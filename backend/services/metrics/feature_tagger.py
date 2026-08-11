"""
Deterministic feature tag extraction from branch names.

Extracts feature/initiative identifiers from branch names using regex patterns.
Default patterns handle common conventions (JIRA tickets, GitHub issues, etc.).
Organisations can override patterns via GovernanceConfig.feature_tag_patterns.

No LLM calls are made here — this is pure regex matching (Track B).
AI-powered enrichment is a separate Track C service (feature_tag_agent.py, Phase 3).
"""

from __future__ import annotations

import logging
import re
from typing import List, Optional, Tuple

_logger = logging.getLogger(__name__)

# Default patterns: list of (regex_pattern, replacement) tuples.
# Patterns are tried in order; first match wins.
# Group \1 in the replacement refers to the first capture group.
DEFAULT_PATTERNS: List[Tuple[str, str]] = [
    # JIRA-style ticket in feature branch: feature/PROJ-123-description -> PROJ-123
    (r"^(?:feature|feat)/([A-Z]+-\d+)", r"\1"),
    # JIRA-style ticket in fix/hotfix/bugfix branch: fix/BUG-456 -> BUG-456
    (r"^(?:fix|bugfix|hotfix)/([A-Z]+-\d+)", r"\1"),
    # JIRA-style ticket in chore/task/refactor branch: chore/INFRA-789 -> INFRA-789
    (r"^(?:chore|task|refactor|docs|test|infra)/([A-Z]+-\d+)", r"\1"),
    # Generic ticket pattern anywhere in branch: any-prefix/TICKET-123-anything -> TICKET-123
    (r"[/\-_]([A-Z]{2,10}-\d+)", r"\1"),
    # GitHub issue number: feature/#123 or fix/issue-123 -> issue-123 or #123
    (r"^(?:feature|feat|fix|bugfix)/(?:issue-?|#?)(\d+)", r"issue-\1"),
    # Remaining feature/* branches without ticket: feature/my-cool-feature -> my-cool-feature
    (r"^(?:feature|feat)/(.+)", r"\1"),
    # Remaining fix/* branches: fix/some-bug -> fix/some-bug (preserve prefix)
    (r"^((?:fix|bugfix|hotfix)/.+)", r"\1"),
]


def extract(branch_name: Optional[str], org_patterns: Optional[List] = None) -> Optional[str]:
    """
    Extract a feature tag from a branch name.

    Args:
        branch_name: Git branch name from the hook payload.
        org_patterns: Optional list of [regex_pattern, replacement] pairs from
                      GovernanceConfig.feature_tag_patterns. Applied BEFORE
                      default patterns when provided.

    Returns:
        Extracted feature tag string, or None if no pattern matched.
    """
    if not branch_name:
        return None

    branch = branch_name.strip()

    # Skip non-feature branches that shouldn't be tagged
    if branch in ("main", "master", "develop", "development", "staging", "production", "release"):
        return None

    # Build combined pattern list: org overrides first, then defaults
    patterns: List[Tuple[str, str]] = []

    if org_patterns:
        for item in org_patterns:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                patterns.append((str(item[0]), str(item[1])))
            elif isinstance(item, dict) and "pattern" in item and "replacement" in item:
                patterns.append((item["pattern"], item["replacement"]))

    patterns.extend(DEFAULT_PATTERNS)

    for pattern, replacement in patterns:
        try:
            match = re.search(pattern, branch, re.IGNORECASE)
            if match:
                # Expand backreferences (\1, \g<name>) directly from the match object.
                # This gives us only the replacement string, NOT the rest of the branch.
                try:
                    tag = match.expand(replacement)
                except re.error:
                    # Fallback: use the whole first group if expansion fails
                    tag = match.group(1) if match.lastindex else match.group(0)
                # Clean up the tag: remove leading slashes, trim, cap at 255 chars
                tag = tag.strip().lstrip("/").strip()[:255]
                if tag:
                    return tag
        except re.error as exc:
            _logger.warning("feature_tagger.invalid_pattern pattern=%r error=%s", pattern, exc)
            continue

    return None


# ── Work type classification (deterministic, Phase 1 Enhancement) ────

# Branch prefix → work type mapping
_BRANCH_WORK_TYPE: dict[str, str] = {
    "feature": "feature",
    "feat": "feature",
    "fix": "bugfix",
    "bugfix": "bugfix",
    "hotfix": "bugfix",
    "refactor": "refactor",
    "chore": "infra",
    "infra": "infra",
    "docs": "documentation",
    "doc": "documentation",
    "test": "testing",
    "security": "security",
    "sec": "security",
}

# File path patterns → work type hints
_FILE_WORK_TYPE_HINTS: list[tuple[str, str]] = [
    (r"(?:test_|_test\.|\.test\.|\.spec\.)", "testing"),
    (r"(?:Dockerfile|docker-compose|\.dockerfile)", "infra"),
    (r"(?:\.ya?ml|Makefile|\.tf|\.hcl|\.toml)", "infra"),
    (r"(?:\.md|\.rst|README|CHANGELOG|docs/)", "documentation"),
    (r"(?:\.github/|\.gitlab-ci|Jenkinsfile|\.circleci)", "infra"),
]


def classify_work_type(
    prompt_intents: Optional[List[str]] = None,
    file_paths: Optional[List[str]] = None,
    branch_name: Optional[str] = None,
    tool_names: Optional[List[str]] = None,
) -> str:
    """
    Classify work type from trace signals using weighted voting.

    Deterministic, no LLM. Uses branch prefix, dominant prompt_intent,
    and file path patterns to determine work type.

    Returns one of: feature, bugfix, refactor, testing, documentation, infra, security
    """
    votes: dict[str, float] = {}

    # Branch prefix vote (weight: 0.4)
    if branch_name:
        prefix = branch_name.split("/")[0].lower()
        if prefix in _BRANCH_WORK_TYPE:
            wt = _BRANCH_WORK_TYPE[prefix]
            votes[wt] = votes.get(wt, 0.0) + 0.4

    # Dominant prompt intent vote (weight: 0.35)
    if prompt_intents:
        from collections import Counter

        intent_counts = Counter(prompt_intents)
        if intent_counts:
            top_intent = intent_counts.most_common(1)[0][0]
            intent_to_work = {
                "code_generation": "feature",
                "debugging": "bugfix",
                "refactoring": "refactor",
                "testing": "testing",
                "documentation": "documentation",
                "architecture": "feature",
                "devops": "infra",
                "security": "security",
            }
            if top_intent in intent_to_work:
                wt = intent_to_work[top_intent]
                votes[wt] = votes.get(wt, 0.0) + 0.35

    # File path pattern votes (weight: 0.25)
    if file_paths:
        file_str = " ".join(file_paths)
        for pattern, work_type in _FILE_WORK_TYPE_HINTS:
            if re.search(pattern, file_str, re.IGNORECASE):
                votes[work_type] = votes.get(work_type, 0.0) + 0.25
                break

    if not votes:
        return "feature"

    return max(votes, key=votes.get)  # type: ignore[arg-type]


def extract_with_fallback(
    branch_name: Optional[str],
    org_patterns: Optional[List] = None,
) -> Optional[str]:
    """
    Extract feature tag, falling back to the sanitized branch name itself
    when no pattern matches (so feature_tag is never null for real branches).
    """
    tag = extract(branch_name, org_patterns)
    if tag:
        return tag

    if not branch_name:
        return None

    # Sanitize branch name as fallback tag (max 255 chars, replace special chars)
    sanitized = re.sub(r"[^\w\-/.]", "-", branch_name).strip("-").strip()
    sanitized = sanitized[:255]
    return sanitized if sanitized else None
