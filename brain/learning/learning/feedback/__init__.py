"""4 feedback ingestion paths. Each produces a FeedbackAtom on `atoms.feedback`."""

from learning.feedback.frontend_votes import emit_frontend_vote
from learning.feedback.ide_accept_reject import emit_ide_event
from learning.feedback.pr_review_votes import emit_pr_review_vote
from learning.feedback.slack_reactions import emit_slack_reaction

__all__ = [
    "emit_frontend_vote",
    "emit_ide_event",
    "emit_pr_review_vote",
    "emit_slack_reaction",
]
