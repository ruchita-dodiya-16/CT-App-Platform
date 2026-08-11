# SCA v2.5 - Spec §11.1 Audit and feedback ORM
from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)

from database.models.base import Base


class SCAAIInvocation(Base):
    __tablename__ = "sca_ai_invocations"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(String(64), nullable=True, index=True)
    agent = Column(String(32), nullable=False)
    prompt_version = Column(String(64), nullable=False)
    model_id = Column(String(128), nullable=False)
    input_hash = Column(String(64), nullable=False)
    output_hash = Column(String(64), nullable=False)
    provenance = Column(JSON, nullable=False, default=dict)
    cost_tokens = Column(Integer, nullable=False, default=0)
    latency_ms = Column(Integer, nullable=False, default=0)
    redaction_applied = Column(Boolean, nullable=False, default=False)
    outcome = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())

    __table_args__ = (Index("ix_sca_ai_invocations_org_created", "org_id", "created_at"),)


class SCAAIFeedback(Base):
    __tablename__ = "sca_ai_feedback"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    org_id = Column(Integer, ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, nullable=True)
    invocation_id = Column(BigInteger, ForeignKey("sca_ai_invocations.id", ondelete="SET NULL"), nullable=True)
    finding_id = Column(String(255), nullable=True)
    rating = Column(String(8), nullable=False)
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
