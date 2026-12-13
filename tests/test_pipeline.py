"""Gauntlet loop logic, with agent sessions and test runs replaced by scripted fakes.

No Docker or API calls: these check that the orchestrator, not the agents, decides
every step, and that every cap ends the run.
"""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from gauntlet.evals.scoring import TestOutcome
from gauntlet.evals.tasks import TASKS_DIR, load_task
from gauntlet.orchestrator import pipeline

SPEC = {
    "summary": "Add labels.",
    "interface": [{"name": "POST /issues/{id}/labels", "contract": "201 with labels."}],
    "acceptance_criteria": [{"id": "AC1", "text": "Adding a label returns 201."}],
}
DISPUTE = {
    "test_file": "tests/test_labels.py", "test_name": "test_x",
    "spec_quote": "201 with labels.", "reason": "The test expects 200.",
}
RESOLUTION = {
    "test_file": "tests/test_labels.py", "test_name": "test_x",
    "verdict": "amended", "reason": "Spec says 201.",
}


def _outcome(passed: bool) -> TestOutcome:
    return TestOutcome(
        passed=passed, counts={"passed": 1} if passed else {"failed": 1},
        summary="1 passed" if passed else "1 failed", output_tail="E   assert 200 == 201",
    )


@dataclass
class Script:
    """What each fake agent does, and what the test gate says after each build/fix."""

    planner_submits_spec: bool = True
    gate_results: list[bool] = field(default_factory=lambda: [True])
    dispute_after: set[str] = field(default_factory=set)
    cost_per_session: float = 0.10
    calls: list[tuple[str, Path, str]] = field(default_factory=list)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Script], None]:
    def install(script: Script) -> None:
        monkeypatch.setattr(pipeline, "RUNS_DIR", tmp_path / "runs")
        gate = iter(script.gate_results)

        def fake_session(
            run: pipeline._Run, role: str, prompt: str, workspace: Path
        ) -> tuple[str, dict[str, Any]]:
            if run.remaining_usd() < 0.05:
                raise pipeline._StopRun("budget")
            name = f"{role}-{sum(s.startswith(role + '-') for s in run.sessions) + 1}"
            run.sessions.append(name)
            script.calls.append((name, workspace, prompt))
            out = run.out / name
            out.mkdir(parents=True)
            if role == "planner" and script.planner_submits_spec:
                (out / "spec.json").write_text(json.dumps(SPEC), encoding="utf-8")
            if role == "tester":
                tests = workspace / "tests" / "test_labels.py"
                tests.write_text(f"# written by {name}\n", encoding="utf-8")
                if "disputes" in prompt:
                    (out / "resolutions").mkdir()
                    (out / "resolutions" / "01.json").write_text(
                        json.dumps(RESOLUTION), encoding="utf-8"
                    )
            if role in ("builder", "fixer"):
                (workspace / "app" / "labels.py").write_text("x = 1\n", encoding="utf-8")
                if name in script.dispute_after:
                    (out / "disputes").mkdir()
                    (out / "disputes" / "01.json").write_text(
                        json.dumps(DISPUTE), encoding="utf-8"
                    )
            run.spent_usd += script.cost_per_session
            return name, {"ok": True, "summary": f"{name} summary", "cost_usd": 0.1}

        def fake_own_tests(repo: Path, adapter: object) -> TestOutcome:
            if repo.name == "tester-repo":
                return _outcome(False)  # new tests fail before any code exists
            if repo.parent.joinpath("out", "diff.patch").exists():
                return _outcome(True)  # the informational run in _finish
            return _outcome(next(gate))

        monkeypatch.setattr(pipeline, "_session", fake_session)
        monkeypatch.setattr(pipeline, "run_own_tests", fake_own_tests)
        monkeypatch.setattr(pipeline, "run_hidden_tests", lambda *a: _outcome(True))

    return install


def _run(budget: float = 5.0) -> pipeline.RunResult:
    return pipeline.run_gauntlet(load_task(TASKS_DIR / "py-issue-labels"), budget_usd=budget)


def test_happy_path_ships(fake: Callable[[Script], None]) -> None:
    script = Script(gate_results=[True])
    fake(script)
    result = _run()
    assert result.sessions == ["planner-1", "tester-1", "builder-1"]
    assert (result.shipped, result.stop_reason, result.status) == (True, "tests_pass", "passed")


def test_tester_only_ever_sees_its_own_repo(fake: Callable[[Script], None]) -> None:
    script = Script(gate_results=[False, True], dispute_after={"builder-1"})
    fake(script)
    result = _run()
    for name, workspace, prompt in script.calls:
        if name.startswith("tester"):
            assert workspace.name == "tester-repo"
            assert "builder-1 summary" not in prompt
        else:
            assert workspace.name == "repo"
    # The tester's tests were copied into the main repo.
    synced = Path(result.run_dir) / "repo" / "tests" / "test_labels.py"
    assert synced.read_text(encoding="utf-8") == "# written by tester-2\n"


def test_fixer_gets_failure_output_and_previous_summary(
    fake: Callable[[Script], None],
) -> None:
    script = Script(gate_results=[False, True])
    fake(script)
    result = _run()
    assert result.sessions == ["planner-1", "tester-1", "builder-1", "fixer-1"]
    assert result.fix_attempts == 1 and result.shipped
    fixer_prompt = next(p for n, _, p in script.calls if n == "fixer-1")
    assert "assert 200 == 201" in fixer_prompt
    assert "builder-1 summary" in fixer_prompt


def test_fix_cap_ends_the_run(fake: Callable[[Script], None]) -> None:
    fake(Script(gate_results=[False] * 10))
    result = _run()
    assert result.fix_attempts == 3
    fixers = [s for s in result.sessions if s.startswith("fixer")]
    assert fixers == ["fixer-1", "fixer-2", "fixer-3"]
    assert (result.shipped, result.stop_reason, result.status) == (False, "fix_cap", "failed")


def test_disputes_go_to_the_tester_and_resolutions_to_the_fixer(
    fake: Callable[[Script], None],
) -> None:
    script = Script(gate_results=[False, True], dispute_after={"builder-1"})
    fake(script)
    result = _run()
    assert result.sessions == ["planner-1", "tester-1", "builder-1", "tester-2", "fixer-1"]
    assert result.dispute_rounds == 1
    fixer_prompt = next(p for n, _, p in script.calls if n == "fixer-1")
    assert "amended" in fixer_prompt


def test_dispute_cap_ends_the_run(fake: Callable[[Script], None]) -> None:
    fake(Script(
        gate_results=[False] * 10, dispute_after={"builder-1", "fixer-1", "fixer-2"},
    ))
    result = _run()
    assert result.dispute_rounds == 2
    assert (result.shipped, result.stop_reason) == (False, "dispute_cap")


def test_missing_spec_stops_before_the_tester(fake: Callable[[Script], None]) -> None:
    fake(Script(planner_submits_spec=False))
    result = _run()
    assert result.sessions == ["planner-1"]
    assert (result.shipped, result.stop_reason) == (False, "planner_failed")


def test_budget_ends_the_run(fake: Callable[[Script], None]) -> None:
    fake(Script(gate_results=[False] * 10, cost_per_session=1.0))
    result = _run(budget=3.5)
    # planner, tester, builder and fixer-1 spend $4.00; nothing is left for fixer-2.
    assert result.sessions == ["planner-1", "tester-1", "builder-1", "fixer-1"]
    assert result.stop_reason == "budget"
    assert not result.shipped
