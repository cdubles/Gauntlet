"""Append-only JSONL trace writer."""

from pathlib import Path
from typing import Any

from gauntlet.tracing.events import EventType, TraceEvent


class TraceWriter:
    """Appends events for one run. Each event is flushed as it is written, so a
    crashed run still leaves a readable trace."""

    def __init__(self, path: Path, *, run_id: str, task_id: str | None, config: str) -> None:
        self.path = path
        self.run_id = run_id
        self.task_id = task_id
        self.config = config
        path.parent.mkdir(parents=True, exist_ok=True)

    def emit(self, agent_role: str, event_type: EventType, **fields: Any) -> TraceEvent:
        event = TraceEvent(
            run_id=self.run_id, task_id=self.task_id, config=self.config,
            agent_role=agent_role, event_type=event_type, **fields,
        )
        with self.path.open("a", encoding="utf-8") as f:
            f.write(event.model_dump_json(exclude_none=True) + "\n")
        return event


def read_trace(path: Path) -> list[TraceEvent]:
    if not path.is_file():
        return []
    return [
        TraceEvent.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
