"""
Unified Webhook Event Contracts.

This module defines the standard Pydantic models for abstracting away provider-specific
webhook payloads into a normalized format for storage and AI Agent consumption.
"""

from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class UnifiedEventContract(BaseModel):
    """
    Standardized payload format for all incoming provider webhooks.

    This contract ensures that downstream processors (like the AI engine)
    do not need to handle provider-specific branching logic (e.g., checking if
    the source is 'github' vs 'azure_devops').
    """

    model_config = ConfigDict(from_attributes=True)

    category: str = Field(
        ..., description="High-level event category (e.g., 'pull_request', 'issue', 'commit', 'message')"
    )
    event_type: str = Field(
        ..., description="Specific state sub-event (e.g., 'pull_request.opened', 'message.created')"
    )
    source: str = Field(..., description="The source provider string (e.g., 'github', 'azure_devops', 'slack')")
    external_id: str = Field(
        ..., description="The provider's canonical ID for the entity (e.g., PR number, issue ID, message TS)"
    )
    timestamp: datetime = Field(..., description="Normalized UTC timestamp of the event")
    metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Normalized payload data. Schema varies by category but is consistent within a category.",
    )
    raw_payload: Optional[Dict[str, Any]] = Field(
        default=None, description="The unmodified original provider payload, preserved for auditing/debugging."
    )
