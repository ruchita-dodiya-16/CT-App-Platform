"""Continuous learning subsystem (V1 §8c).

4 feedback paths → 1 FeedbackAtom → 4 learning loops:
  - calibration (weekly temperature scaling per atom_type per org)
  - decay      (false-positive + stale atom degradation)
  - finetune   (monthly LoRA reranker; eval-gated)
  - active_learning (uncertainty sampling → review queue)
"""
