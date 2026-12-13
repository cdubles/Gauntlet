"""Pipeline steps, gates, the fix loop, and the fix/veto/dispute caps.

Today this runs config A (one agent). The gauntlet roles plug in here next.

Layout of one run:

    runs/<run_id>/repo/              the run's own git repo (fixture + setup patch)
    runs/<run_id>/out/job-*.json     what each agent container was asked to do
    runs/<run_id>/out/trace.jsonl    every event, from the host and the containers
    runs/<run_id>/out/session-*.json each agent session's result
    runs/<run_id>/out/diff.patch     everything the agents changed
    runs/<run_id>/out/result.json    the scored outcome
"""

import json
import secrets
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from gauntlet import config
from gauntlet.adapters import get_adapter
from gauntlet.agents.runner import AgentJob
from gauntlet.evals.scoring import TestOutcome, run_hidden_tests, run_own_tests
from gauntlet.evals.tasks import EvalTask
from gauntlet.sandbox.container import run_agent
from gauntlet.sandbox.worktree import create_run_repo, diff_since_start
from gauntlet.tracing.writer import TraceWriter

RUNS_DIR = config.REPO_ROOT / "runs"
ORCHESTRATOR = "orchestrator"

RunStatus = Literal["passed", "failed", "error"]


@dataclass
class RunResult:
    run_id: str
    task_id: str
    config: str
    status: RunStatus
    hidden_tests: TestOutcome | None
    own_tests: TestOutcome | None
    cost_usd: float
    tokens_in: int
    tokens_out: int
    agent_duration_ms: int
    diff_lines: int
    run_dir: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def new_run_id(task_id: str, config_name: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return f"{task_id}-{config_name.lower()}-{stamp}-{secrets.token_hex(2)}"


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def run_single_agent(
    task: EvalTask,
    *,
    budget_usd: float = config.DEFAULT_RUN_BUDGET_USD,
    max_turns: int = config.DEFAULT_MAX_TURNS,
    timeout_s: float = config.RUN_TIMEOUT_S,
) -> RunResult:
    """Config A: one agent session implements the request; hidden tests decide."""
    config_name = "A"
    adapter = get_adapter(task.language)
    run_id = new_run_id(task.id, config_name)
    run_dir = RUNS_DIR / run_id
    repo, out = run_dir / "repo", run_dir / "out"
    out.mkdir(parents=True)
    tracer = TraceWriter(out / "trace.jsonl", run_id=run_id, task_id=task.id, config=config_name)
    notes: list[str] = []

    tracer.emit(ORCHESTRATOR, "start", data={
        "language": task.language, "kind": task.kind, "budget_usd": budget_usd,
        "max_turns": max_turns, "model": config.MODELS["single"],
    })
    create_run_repo(task.fixture_dir, repo, task.setup_patch)

    job = AgentJob(
        run_id=run_id, task_id=task.id, config=config_name, role="single",
        language=task.language, prompt=task.request.strip(), budget_usd=budget_usd,
        max_turns=max_turns,
    )
    (out / "job-single.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")
    container = run_agent(
        run_id=run_id, image=adapter.sandbox_image, repo=repo, out_dir=out,
        command=["python", "-m", "gauntlet.agents.runner", "/out/job-single.json"],
        timeout_s=timeout_s,
    )
    if container.returncode != 0:
        notes.append(f"agent container exited with code {container.returncode}")
        (out / "agent-stderr.txt").write_text(container.stderr[-20_000:], encoding="utf-8")

    session = _read_json(out / "session-single.json") or {}
    if not session:
        notes.append("agent session produced no result")
    elif not session.get("ok"):
        notes.append(f"agent session ended with {session.get('stop_reason')}")

    diff = diff_since_start(repo)
    (out / "diff.patch").write_text(diff, encoding="utf-8")

    hidden = run_hidden_tests(task, repo, adapter)
    tracer.emit(ORCHESTRATOR, "gate_result", data={"gate": "hidden_tests", **hidden.to_dict()})
    own = run_own_tests(repo, adapter)
    tracer.emit(ORCHESTRATOR, "gate_result", data={"gate": "own_tests", **own.to_dict()})

    status: RunStatus
    if not session and not diff:
        status = "error"
    else:
        status = "passed" if hidden.passed else "failed"

    result = RunResult(
        run_id=run_id, task_id=task.id, config=config_name, status=status,
        hidden_tests=hidden, own_tests=own,
        cost_usd=float(session.get("cost_usd", 0.0)),
        tokens_in=int(session.get("tokens_in", 0)),
        tokens_out=int(session.get("tokens_out", 0)),
        agent_duration_ms=int(session.get("duration_ms", 0)),
        diff_lines=diff.count("\n"),
        run_dir=str(run_dir),
        notes=notes,
    )
    tracer.emit(ORCHESTRATOR, "end", cost_usd=result.cost_usd, data={"status": status})
    (out / "result.json").write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return result
