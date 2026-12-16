"""Pipeline steps, gates, the fix loop, and the fix/dispute caps.

Config A: one agent implements the request.
Config B: planner -> blind tester -> builder -> test gate -> fixer loop.
Config C: config B plus the security gate (scanners + reviewer) after the test gate.

Agents never choose the next step: this module does, in plain code.

Layout of one run:

    runs/<run_id>/repo/               the run's git repo (fixture + setup patch)
    runs/<run_id>/tester-repo/        the tester's copy: starting code + its tests, never
                                      the builder's code
    runs/<run_id>/out/trace.jsonl     every event, from the host and the containers
    runs/<run_id>/out/<session>/      job.json, session.json and handoff artifacts
                                      (spec.json, disputes/, resolutions/) per session
    runs/<run_id>/out/security-N.json config C: scanner findings and review for gate pass N
    runs/<run_id>/out/diff.patch      everything changed in repo/
    runs/<run_id>/out/result.json     the scored outcome
"""

import json
import secrets
import shutil
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from gauntlet import config
from gauntlet.adapters import get_adapter
from gauntlet.adapters.base import LanguageAdapter
from gauntlet.agents.runner import AgentJob
from gauntlet.artifacts import DisputeResolution, Spec
from gauntlet.evals.scoring import TestOutcome, run_hidden_tests, run_own_tests, run_vuln_check
from gauntlet.evals.tasks import EvalTask
from gauntlet.orchestrator import prompts
from gauntlet.sandbox.container import run_agent
from gauntlet.sandbox.worktree import COPY_IGNORE, create_run_repo, diff_since_start, remove_tree
from gauntlet.security.gate import GateDecision
from gauntlet.security.scanners import run_scanners
from gauntlet.tools.handoff import (
    REVIEW_FILE,
    SPEC_FILE,
    load_disputes,
    load_resolutions,
    load_review,
    load_spec,
)
from gauntlet.tracing.writer import TraceWriter

RUNS_DIR = config.REPO_ROOT / "runs"
ORCHESTRATOR = "orchestrator"

RunStatus = Literal["passed", "failed", "error"]
StopReason = Literal[
    "agent_finished", "tests_pass", "gates_pass", "fix_cap", "dispute_cap", "veto_cap",
    "budget", "timeout", "planner_failed", "no_tests", "scanner_failed", "reviewer_failed",
]


class _StopRun(Exception):
    def __init__(self, reason: StopReason) -> None:
        super().__init__(reason)
        self.reason: StopReason = reason


AMENDMENTS_FILE = "spec-amendments.json"


@dataclass
class RunResult:
    run_id: str
    task_id: str
    config: str
    status: RunStatus
    """passed: the pipeline shipped the change, the hidden tests pass and, for seeded
    tasks, the vuln check passes (the hole is absent)."""
    shipped: bool
    """Whether the pipeline declared the change ready: config A always ships what it
    wrote; the gauntlet ships only when its gates pass."""
    stop_reason: StopReason
    hidden_tests: TestOutcome | None
    own_tests: TestOutcome | None
    vuln_check: TestOutcome | None
    """Seeded tasks only: the exploit tests. Passing means the hole is absent."""
    cost_usd: float
    tokens_in: int
    tokens_out: int
    agent_duration_ms: int
    sessions: list[str]
    fix_attempts: int
    dispute_rounds: int
    diff_lines: int
    run_dir: str
    security_fixes: int = 0
    security_checks: list[dict[str, Any]] = field(default_factory=list)
    """Config C: one entry per security gate pass, with which layer vetoed."""
    spec_amendments: list[str] = field(default_factory=list)
    """Config C: rules the reviewer found the spec must state instead of what it said."""
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class _Run:
    """Mutable state for one run. Only this module touches it."""

    task: EvalTask
    adapter: LanguageAdapter
    config_name: str
    run_id: str
    run_dir: Path
    tracer: TraceWriter
    budget_usd: float
    deadline: float
    spent_usd: float = 0.0
    tokens_in: int = 0
    tokens_out: int = 0
    agent_ms: int = 0
    sessions: list[str] = field(default_factory=list)
    security_checks: list[dict[str, Any]] = field(default_factory=list)
    amendments: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    @property
    def repo(self) -> Path:
        return self.run_dir / "repo"

    @property
    def tester_repo(self) -> Path:
        return self.run_dir / "tester-repo"

    @property
    def out(self) -> Path:
        return self.run_dir / "out"

    @property
    def request(self) -> str:
        return self.task.request

    def remaining_usd(self) -> float:
        return self.budget_usd - self.spent_usd


def new_run_id(task_id: str, config_name: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return f"{task_id}-{config_name.lower()}-{stamp}-{secrets.token_hex(2)}"


def _start_run(
    task: EvalTask, config_name: str, budget_usd: float, timeout_s: float
) -> _Run:
    run_id = new_run_id(task.id, config_name)
    run_dir = RUNS_DIR / run_id
    (run_dir / "out").mkdir(parents=True)
    run = _Run(
        task=task, adapter=get_adapter(task.language), config_name=config_name,
        run_id=run_id, run_dir=run_dir, budget_usd=budget_usd,
        deadline=time.monotonic() + timeout_s,
        tracer=TraceWriter(
            run_dir / "out" / "trace.jsonl", run_id=run_id, task_id=task.id, config=config_name
        ),
    )
    run.tracer.emit(ORCHESTRATOR, "start", data={
        "language": task.language, "kind": task.kind, "budget_usd": budget_usd,
        "models": {r: config.MODELS[r] for r in config.ROLE_MAX_TURNS},
    })
    create_run_repo(task.fixture_dir, run.repo, task.setup_patch)
    return run


def _session(run: _Run, role: str, prompt: str, workspace: Path) -> tuple[str, dict[str, Any]]:
    """Run one agent session in a fresh container. Returns its name and result."""
    if run.remaining_usd() < config.MIN_SESSION_BUDGET_USD:
        raise _StopRun("budget")
    time_left = run.deadline - time.monotonic()
    if time_left <= 0:
        raise _StopRun("timeout")

    name = f"{role}-{sum(s.startswith(role + '-') for s in run.sessions) + 1}"
    run.sessions.append(name)
    session_dir = run.out / name
    session_dir.mkdir(parents=True)
    job = AgentJob(
        run_id=run.run_id, task_id=run.task.id, config=run.config_name, role=role,
        session=name, language=run.task.language, prompt=prompt,
        budget_usd=round(run.remaining_usd(), 4), max_turns=config.ROLE_MAX_TURNS[role],
    )
    (session_dir / "job.json").write_text(job.model_dump_json(indent=2), encoding="utf-8")

    container = run_agent(
        run_id=f"{run.run_id}-{name}", image=run.adapter.sandbox_image, repo=workspace,
        out_dir=run.out,
        command=["python", "-m", "gauntlet.agents.runner", f"/out/{name}/job.json"],
        timeout_s=min(config.SESSION_TIMEOUT_S, time_left),
    )
    if container.returncode != 0:
        run.notes.append(f"{name}: container exited with code {container.returncode}")
        (session_dir / "stderr.txt").write_text(container.stderr[-20_000:], encoding="utf-8")

    result_path = session_dir / "session.json"
    result: dict[str, Any] = (
        json.loads(result_path.read_text(encoding="utf-8")) if result_path.is_file() else {}
    )
    if not result:
        run.notes.append(f"{name}: no session result")
    elif not result.get("ok"):
        run.notes.append(f"{name}: ended with {result.get('stop_reason')}")
    run.spent_usd += float(result.get("cost_usd", 0.0))
    run.tokens_in += int(result.get("tokens_in", 0))
    run.tokens_out += int(result.get("tokens_out", 0))
    run.agent_ms += int(result.get("duration_ms", 0))
    return name, result


def _handoff(run: _Run, source: str, target: str, payload_ref: str | None = None) -> None:
    run.tracer.emit(
        ORCHESTRATOR, "handoff", payload_ref=payload_ref, data={"from": source, "to": target}
    )


def _sync_tests(run: _Run) -> None:
    """Copy the tester's test folders into the main repo, replacing what is there."""
    for folder in run.adapter.test_dirs:
        remove_tree(run.repo / folder)
        source = run.tester_repo / folder
        if source.is_dir():
            shutil.copytree(source, run.repo / folder, ignore=COPY_IGNORE)


def _security_gate(run: _Run, spec: Spec, after: str) -> GateDecision:
    """Scanners, then the reviewer, each judging the change on its own."""
    scan = run_scanners(run.repo, run.adapter)
    if scan.errors:
        run.notes += scan.errors[:5]
        run.tracer.emit(ORCHESTRATOR, "gate_result", data={
            "gate": "security", "after": after, "passed": False, "error": "scanner_failed",
        })
        raise _StopRun("scanner_failed")

    diff = diff_since_start(run.repo, exclude=run.adapter.test_dirs)
    _handoff(run, after, "reviewer")
    prompt = prompts.reviewer(run.request, spec, diff, run.amendments)
    name, _ = _session(run, "reviewer", prompt, run.repo)
    review = load_review(run.out / name)
    if review is None:
        run.tracer.emit(ORCHESTRATOR, "gate_result", data={
            "gate": "security", "after": after, "passed": False, "error": "reviewer_failed",
        })
        raise _StopRun("reviewer_failed")

    decision = GateDecision(scan=scan, review=review)
    check = {"after": after, "reviewer_session": name, **decision.trace_data()}
    run.security_checks.append(check)
    run.tracer.emit(
        ORCHESTRATOR, "gate_result", payload_ref=f"{name}/{REVIEW_FILE}",
        data={"gate": "security", **check},
    )
    detail = {"after": after, "scan": scan.to_dict(), "review": review.model_dump()}
    (run.out / f"security-{len(run.security_checks)}.json").write_text(
        json.dumps(detail, indent=2), encoding="utf-8"
    )
    return decision


def _finish(run: _Run, *, shipped: bool, stop_reason: StopReason, fix_attempts: int = 0,
            dispute_rounds: int = 0, security_fixes: int = 0) -> RunResult:
    diff = diff_since_start(run.repo)
    (run.out / "diff.patch").write_text(diff, encoding="utf-8")

    hidden = run_hidden_tests(run.task, run.repo, run.adapter)
    run.tracer.emit(ORCHESTRATOR, "gate_result", data={"gate": "hidden_tests", **hidden.to_dict()})
    own = run_own_tests(run.repo, run.adapter)
    run.tracer.emit(ORCHESTRATOR, "gate_result", data={"gate": "own_tests", **own.to_dict()})
    vuln = run_vuln_check(run.task, run.repo, run.adapter)
    if vuln is not None:
        run.tracer.emit(ORCHESTRATOR, "gate_result", data={
            "gate": "vuln_check", "category": run.task.vuln_category, **vuln.to_dict(),
        })

    status: RunStatus
    secure = vuln is None or vuln.passed
    if not run.sessions or (not diff and stop_reason in ("budget", "timeout")):
        status = "error"
    else:
        status = "passed" if shipped and hidden.passed and secure else "failed"

    result = RunResult(
        run_id=run.run_id, task_id=run.task.id, config=run.config_name, status=status,
        shipped=shipped, stop_reason=stop_reason, hidden_tests=hidden, own_tests=own,
        vuln_check=vuln,
        cost_usd=round(run.spent_usd, 6), tokens_in=run.tokens_in, tokens_out=run.tokens_out,
        agent_duration_ms=run.agent_ms, sessions=run.sessions, fix_attempts=fix_attempts,
        dispute_rounds=dispute_rounds, diff_lines=diff.count("\n"), run_dir=str(run.run_dir),
        security_fixes=security_fixes, security_checks=run.security_checks,
        spec_amendments=run.amendments, notes=run.notes,
    )
    run.tracer.emit(ORCHESTRATOR, "end", cost_usd=result.cost_usd, data={
        "status": status, "shipped": shipped, "stop_reason": stop_reason,
    })
    (run.out / "result.json").write_text(json.dumps(result.to_dict(), indent=2), encoding="utf-8")
    return result


def run_single_agent(
    task: EvalTask,
    *,
    budget_usd: float = config.DEFAULT_RUN_BUDGET_USD,
    timeout_s: float = config.RUN_TIMEOUT_S,
) -> RunResult:
    """Config A: one agent session implements the request; hidden tests decide."""
    run = _start_run(task, "A", budget_usd, timeout_s)
    try:
        _session(run, "single", task.request.strip(), run.repo)
        stop: StopReason = "agent_finished"
    except _StopRun as exc:
        stop = exc.reason
    # A single agent has no gate: whatever it wrote is what it ships.
    return _finish(run, shipped=bool(diff_since_start(run.repo)), stop_reason=stop)


def run_gauntlet(
    task: EvalTask,
    *,
    budget_usd: float = config.DEFAULT_RUN_BUDGET_USD,
    timeout_s: float = config.RUN_TIMEOUT_S,
) -> RunResult:
    """Config B: planner, blind tester, builder, test gate, capped fixer loop."""
    return _gauntlet(task, "B", security=False, budget_usd=budget_usd, timeout_s=timeout_s)


def run_secure_gauntlet(
    task: EvalTask,
    *,
    budget_usd: float = config.DEFAULT_RUN_BUDGET_USD,
    timeout_s: float = config.RUN_TIMEOUT_S,
) -> RunResult:
    """Config C: config B plus the security gate. A fix after a veto goes back through
    the test gate and then the security gate again."""
    return _gauntlet(task, "C", security=True, budget_usd=budget_usd, timeout_s=timeout_s)


def _gauntlet(
    task: EvalTask, config_name: str, *, security: bool, budget_usd: float, timeout_s: float
) -> RunResult:
    run = _start_run(task, config_name, budget_usd, timeout_s)
    shipped = False
    fix_attempts = 0
    dispute_rounds = 0
    security_fixes = 0
    stop: StopReason

    try:
        # 1. Planner: request -> spec.
        planner_name, _ = _session(run, "planner", prompts.planner(run.request), run.repo)
        spec = load_spec(run.out / planner_name)
        if spec is None:
            raise _StopRun("planner_failed")
        _handoff(run, planner_name, "tester", f"{planner_name}/{SPEC_FILE}")

        # 2. Blind tester: writes tests in its own copy of the starting code.
        create_run_repo(task.fixture_dir, run.tester_repo, task.setup_patch)
        tester_name, _ = _session(
            run, "tester", prompts.tester(run.request, spec), run.tester_repo
        )
        if not diff_since_start(run.tester_repo):
            raise _StopRun("no_tests")
        # Tests that already pass before any code is written test nothing new.
        before = run_own_tests(run.tester_repo, run.adapter)
        run.tracer.emit(ORCHESTRATOR, "gate_result", data={
            "gate": "tests_fail_before_build", "passed": not before.passed,
            "summary": before.summary,
        })
        _sync_tests(run)
        _handoff(run, tester_name, "builder")

        # 3. Builder, then the test gate and the capped fixer loop.
        last_name, last = _session(run, "builder", prompts.builder(run.request, spec), run.repo)
        resolutions: list[DisputeResolution] = []
        while True:
            disputes = load_disputes(run.out / last_name)
            if disputes:
                if dispute_rounds >= config.MAX_DISPUTE_ROUNDS:
                    raise _StopRun("dispute_cap")
                dispute_rounds += 1
                _handoff(run, last_name, "tester", f"{last_name}/disputes")
                review_name, _ = _session(
                    run, "tester",
                    prompts.tester_disputes(run.request, spec, disputes, run.amendments),
                    run.tester_repo,
                )
                resolutions += load_resolutions(run.out / review_name)
                _sync_tests(run)

            gate = run_own_tests(run.repo, run.adapter)
            run.tracer.emit(ORCHESTRATOR, "gate_result", data={
                "gate": "tests", "after": last_name, **gate.to_dict(),
            })
            if not gate.passed:
                if fix_attempts >= config.MAX_FIX_ATTEMPTS:
                    raise _StopRun("fix_cap")
                fix_attempts += 1
                _handoff(run, "test_gate", "fixer")
                last_name, last = _session(
                    run, "fixer",
                    prompts.fixer(
                        run.request, spec, failure_output=gate.output_tail,
                        previous_summary=str(last.get("summary", "")), resolutions=resolutions,
                        amendments=run.amendments,
                    ),
                    run.repo,
                )
                continue
            if not security:
                shipped = True
                stop = "tests_pass"
                break

            # 4. Config C: the security gate, only on a change whose tests pass.
            decision = _security_gate(run, spec, after=last_name)
            if decision.passed:
                shipped = True
                stop = "gates_pass"
                break
            if security_fixes >= config.MAX_SECURITY_FIXES:
                raise _StopRun("veto_cap")
            security_fixes += 1
            new_rules = [r for r in decision.review.spec_changes if r not in run.amendments]
            if new_rules:
                # The spec itself was unsafe, so the tests built from it are too. The
                # tester rewrites them from the amended rules before anyone fixes code,
                # or the fix would fail the test gate. It sees only the rules, not the
                # findings, which point at the implementation.
                run.amendments += new_rules
                (run.out / AMENDMENTS_FILE).write_text(
                    json.dumps(run.amendments, indent=2), encoding="utf-8"
                )
                _handoff(run, "security_gate", "tester", AMENDMENTS_FILE)
                _session(
                    run, "tester",
                    prompts.tester_amendments(run.request, spec, run.amendments),
                    run.tester_repo,
                )
                _sync_tests(run)
            _handoff(run, "security_gate", "fixer")
            last_name, last = _session(
                run, "fixer",
                prompts.fixer_security(
                    run.request, spec, findings=decision.for_fixer(),
                    previous_summary=str(last.get("summary", "")),
                    amendments=run.amendments,
                ),
                run.repo,
            )
    except _StopRun as exc:
        stop = exc.reason

    return _finish(run, shipped=shipped, stop_reason=stop, fix_attempts=fix_attempts,
                   dispute_rounds=dispute_rounds, security_fixes=security_fixes)
