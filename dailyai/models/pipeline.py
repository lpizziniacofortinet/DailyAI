"""Data models for pipeline tracking, audit logs, and performance metrics."""

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from dailyai.models.article import DomainType


class DeliveryStatus(str, Enum):
    """Aggregate delivery status for a pipeline run."""

    DELIVERED = "DELIVERED"
    PARTIAL = "PARTIAL"
    FAILED = "FAILED"
    SAVED_ONLY = "SAVED_ONLY"
    PENDING = "PENDING"


class ChannelDeliveryOutcome(BaseModel):
    """Per-channel delivery audit record."""

    channel: str = Field(..., description="Normalized channel identifier (e.g. file_export, email, slack, teams, discord)")
    enabled: bool = Field(default=True, description="Whether this channel was enabled for delivery")
    attempted: bool = Field(default=True, description="Whether a delivery attempt was executed")
    status: Literal["SUCCESS", "FAILED", "SKIPPED"] = Field(
        ...,
        description="Channel-level delivery outcome",
    )
    error: Optional[str] = Field(default=None, description="Sanitized error detail if delivery failed")
    completed_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="UTC timestamp when this channel completed",
    )


class AgentExecutionRecord(BaseModel):
    """Audit record capturing an individual agent's execution performance."""
    agent_name: str = Field(..., description="Name of the agent")
    started_at: datetime = Field(..., description="Execution start timestamp")
    finished_at: datetime = Field(..., description="Execution completion timestamp")
    duration_seconds: float = Field(..., description="Execution duration in seconds")
    items_in: int = Field(default=0, description="Count of input items processed")
    items_out: int = Field(default=0, description="Count of output items produced")
    status: Literal["SUCCESS", "PARTIAL_SUCCESS", "FAILED"] = Field(
        default="SUCCESS",
        description="Outcome of agent run",
    )
    errors: List[str] = Field(default_factory=list, description="Errors or warnings captured")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Diagnostic metadata")


class LLMUsage(BaseModel):
    """Aggregated LLM usage for a run or a single stage."""

    calls: int = Field(default=0, description="LLM requests attempted")
    failed_calls: int = Field(default=0, description="LLM requests that raised an error")
    input_tokens: int = Field(default=0, description="Prompt tokens (reported or estimated)")
    output_tokens: int = Field(default=0, description="Completion tokens (reported or estimated)")
    tokens_estimated: bool = Field(
        default=False,
        description="True if any token count was estimated because the provider did not report it",
    )
    estimated_cost_usd: Optional[float] = Field(
        default=None,
        description="Estimated cost; None when no per-token price is configured",
    )
    cost_partial: bool = Field(
        default=False,
        description="True when only one of the input/output prices is configured, so the estimate covers only that part",
    )

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def add(self, other: "LLMUsage") -> None:
        self.calls += other.calls
        self.failed_calls += other.failed_calls
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.tokens_estimated = self.tokens_estimated or other.tokens_estimated
        self.cost_partial = self.cost_partial or other.cost_partial
        if other.estimated_cost_usd is not None:
            self.estimated_cost_usd = round((self.estimated_cost_usd or 0.0) + other.estimated_cost_usd, 6)


class PipelineRunReport(BaseModel):
    """Comprehensive execution summary for a full pipeline run."""
    run_id: str = Field(..., description="Unique pipeline execution identifier")
    started_at: datetime = Field(..., description="Pipeline start timestamp")
    finished_at: datetime = Field(..., description="Pipeline completion timestamp")
    duration_seconds: float = Field(..., description="Total pipeline runtime in seconds")

    drafts_collected: int = Field(default=0, description="Number of drafts produced by Agent 1")
    articles_verified: int = Field(default=0, description="Number of drafts approved by Agent 2")
    articles_rejected: int = Field(default=0, description="Number of drafts rejected by Agent 2")
    articles_published: int = Field(default=0, description="Number of articles included in newsletter")

    domain_breakdown: Dict[DomainType, int] = Field(
        default_factory=dict,
        description="Published articles per domain",
    )
    agent_records: List[AgentExecutionRecord] = Field(
        default_factory=list,
        description="Execution trace for each agent",
    )
    delivery_outcomes: List[ChannelDeliveryOutcome] = Field(
        default_factory=list,
        description="Per-channel delivery outcomes across archive, email, and webhooks",
    )
    quarantined_items: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Audit details of articles quarantined or rejected during research/fact-check",
    )
    delivery_status: str = Field(default=DeliveryStatus.PENDING.value, description="Aggregate delivery outcome status")
    run_status: Literal["SUCCESS", "PARTIAL", "FAILED"] = Field(
        default="SUCCESS",
        description="Overall pipeline execution status",
    )
    is_success: bool = Field(default=True, description="Whether overall pipeline succeeded without failure")
    report_persisted: bool = Field(default=True, description="Whether this report was durably persisted")
    errors: List[str] = Field(default_factory=list, description="Any critical or non-fatal error messages")
    newsletter_id: Optional[str] = Field(default=None, description="Generated newsletter ID if created")
    llm_usage: LLMUsage = Field(default_factory=LLMUsage, description="Total LLM usage for the run")
    llm_usage_by_stage: Dict[str, LLMUsage] = Field(
        default_factory=dict,
        description="LLM usage per pipeline stage (research, fact_check, newsletter)",
    )
