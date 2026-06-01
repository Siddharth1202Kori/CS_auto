"""Pydantic schemas for LangGraph node I/O and API responses."""

from typing import Any

from pydantic import BaseModel, Field


class ClassificationResult(BaseModel):
    priority: str = Field(
        description="Ticket priority: Low, Medium, High, or Escalated"
    )
    confidence: float = Field(
        ge=0.0, le=1.0, description="Classifier confidence score 0.0-1.0"
    )
    reasoning: str = Field(description="One-sentence reasoning for the classification")
    raw_output: str | None = Field(
        default=None, description="Raw LLM output before parsing — for audit log"
    )


class TicketState(BaseModel):
    """LangGraph state object passed between nodes."""

    ticket_id: int
    message: str
    source: str
    customer_id: int | None = None

    # Populated by classifier node
    classification: ClassificationResult | None = None

    # Populated by retriever node (Stage 3)
    customer_profile: dict[str, Any] | None = None
    order_history: list[dict[str, Any]] | None = None
    retrieved_chunks: list[str] | None = None

    # Populated by drafter node (Stage 3)
    draft_response: str | None = None
    draft_confidence: float | None = None

    # Control
    error: str | None = None
    route: str | None = None  # "auto_send" | "hitl"
