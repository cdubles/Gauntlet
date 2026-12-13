"""Entry point inside the sandbox container: run one agent session from a job file.

Usage (inside the container): python -m gauntlet.agents.runner /out/job.json

Reads the job, runs the role's session against /workspace, appends events to
/out/trace.jsonl, and writes the session's artifacts and result to /out/<session>/.
"""

import asyncio
import json
import sys
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from gauntlet.adapters import get_adapter
from gauntlet.agents.roles import ROLES
from gauntlet.agents.session import run_session
from gauntlet.tracing.writer import TraceWriter

WORKSPACE = Path("/workspace")
OUT = Path("/out")


class AgentJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    task_id: str | None
    config: str
    role: str
    session: str = Field(pattern=r"^[a-z]+-\d+$")
    """Unique name for this session within the run, e.g. builder-1. Names its output folder."""
    language: str
    prompt: str
    budget_usd: float
    max_turns: int


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python -m gauntlet.agents.runner <job.json>", file=sys.stderr)
        return 2
    job = AgentJob.model_validate_json(Path(sys.argv[1]).read_text(encoding="utf-8"))
    adapter = get_adapter(job.language)
    role = ROLES[job.role](adapter)
    tracer = TraceWriter(
        OUT / "trace.jsonl", run_id=job.run_id, task_id=job.task_id, config=job.config
    )
    session_dir = OUT / job.session
    session_dir.mkdir(parents=True, exist_ok=True)
    result = asyncio.run(
        run_session(
            role, job.prompt, repo=WORKSPACE, out_dir=session_dir, adapter=adapter,
            tracer=tracer, budget_usd=job.budget_usd, max_turns=job.max_turns,
        )
    )
    (session_dir / "session.json").write_text(
        json.dumps(result.to_dict(), indent=2), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
