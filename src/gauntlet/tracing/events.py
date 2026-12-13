"""Trace event schema. One JSON object per line in runs/<run_id>/out/trace.jsonl."""

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EventType = Literal["start", "tool_call", "tool_denied", "handoff", "gate_result", "end"]


def utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class TraceEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    task_id: str | None
    config: str
    agent_role: str
    """The role that produced the event, or "orchestrator" for host-side events."""
    event_type: EventType
    timestamp: str = Field(default_factory=utc_now)
    tool_name: str | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    duration_ms: int | None = None
    payload_ref: str | None = None
    """A file in the run's out/ folder holding the full payload, if any."""
    data: dict[str, Any] = Field(default_factory=dict)
    """Small structured details. Never file contents or secrets."""
