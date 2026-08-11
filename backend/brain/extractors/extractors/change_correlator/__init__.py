"""change_correlator — only producer of ChangeAtoms.

Mints `change_id` on `secure_intent`. Propagates via priority order:
  1. secure_intent (mint)
  2. git trailer  `Change-Id: chg_<ulid>`
  3. branch name  `chg_<ulid>/...`
  4. PR marker    `<!-- change-id: chg_<ulid> -->`
  5. similarity match (path + author + time, last 14d, conf < 0.8)
  6. incident back-link (within 30d window, on runtime/incident events)
"""

from extractors.change_correlator.correlator import ChangeCorrelator

__all__ = ["ChangeCorrelator"]
