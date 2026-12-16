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
from gauntlet.security.scanners import ScanFinding, ScanResult

SPEC = {
    "summary": "Add labels.",
    "interface": [{"name": "POST /issues/{id}/labels", "contract": "201 with labels."}],
    "acceptance_criteria": [{"id": "AC1", "text": "Adding a label returns 201."}],
}
DISPUTE = {
    "test_file": "tests/test_labels.py", "test_name": "test_x",
    "spec_quote": "201 with labels.", "reason": "The test expects 200.",
}
REVIEW_VETO = {
    "verdict": "veto", "summary": "IDOR.",
    "findings": [{
        "severity": "high", "category": "authorization", "file": "app/labels.py",
        "line": 1, "description": "Any member can label any issue.",
        "fix": "CHECK-OWNERSHIP before changing labels.",
    }],
}
RULE = "Only the issue's reporter, its assignee or an admin may change its labels."
REVIEW_SPEC_VETO = {
    "verdict": "veto", "summary": "The spec lets anyone label any issue.",
    "findings": [{**REVIEW_VETO["findings"][0], "spec_change": RULE}],  # type: ignore[index]
}
REVIEW_APPROVE = {"verdict": "approve", "summary": "Fine.", "findings": []}
SCANNER_HIT = ScanFinding(
    "bandit", "B608", "medium", "medium", "app/labels.py", 1, "SQL injection."
)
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
    reviews: list[str] = field(default_factory=lambda: ["approve"])
    """Config C: each reviewer session's verdict: approve, veto, spec_veto (a veto whose
    finding overrules the spec), or none (no review)."""
    scanner_blocks: list[bool] = field(default_factory=lambda: [False])
    calls: list[tuple[str, Path, str]] = field(default_factory=list)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Callable[[Script], None]:
    def install(script: Script) -> None:
        monkeypatch.setattr(pipeline, "RUNS_DIR", tmp_path / "runs")
        gate = iter(script.gate_results)
        reviews = iter(script.reviews)
        scans = iter(script.scanner_blocks)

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
            if role == "reviewer":
                verdict = next(reviews)
                if verdict != "none":
                    review = {"veto": REVIEW_VETO, "spec_veto": REVIEW_SPEC_VETO}.get(
                        verdict, REVIEW_APPROVE
                    )
                    (out / "review.json").write_text(json.dumps(review), encoding="utf-8")
            run.spent_usd += script.cost_per_session
            return name, {"ok": True, "summary": f"{name} summary", "cost_usd": 0.1}

        def fake_own_tests(repo: Path, adapter: object) -> TestOutcome:
            if repo.name == "tester-repo":
                return _outcome(False)  # new tests fail before any code exists
            if repo.parent.joinpath("out", "diff.patch").exists():
                return _outcome(True)  # the informational run in _finish
            return _outcome(next(gate))

        def fake_scanners(repo: Path, adapter: object) -> ScanResult:
            return ScanResult(files=["app/labels.py"],
                              findings=[SCANNER_HIT] if next(scans) else [])

        monkeypatch.setattr(pipeline, "_session", fake_session)
        monkeypatch.setattr(pipeline, "run_scanners", fake_scanners)
        monkeypatch.setattr(pipeline, "run_own_tests", fake_own_tests)
        monkeypatch.setattr(pipeline, "run_hidden_tests", lambda *a: _outcome(True))
        monkeypatch.setattr(pipeline, "run_vuln_check", lambda *a: None)

    return install


def _run(budget: float = 5.0) -> pipeline.RunResult:
    return pipeline.run_gauntlet(load_task(TASKS_DIR / "py-issue-labels"), budget_usd=budget)


def _run_c(budget: float = 10.0) -> pipeline.RunResult:
    return pipeline.run_secure_gauntlet(
        load_task(TASKS_DIR / "py-issue-labels"), budget_usd=budget
    )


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


# Config C: the security gate.


def test_config_b_never_runs_the_security_gate(fake: Callable[[Script], None]) -> None:
    script = Script(gate_results=[True], scanner_blocks=[], reviews=[])
    fake(script)  # empty scripts: any scan or review would raise StopIteration
    result = _run()
    assert result.stop_reason == "tests_pass" and result.security_checks == []


def test_c_ships_when_both_layers_pass(fake: Callable[[Script], None]) -> None:
    fake(Script(gate_results=[True], reviews=["approve"], scanner_blocks=[False]))
    result = _run_c()
    assert result.sessions == ["planner-1", "tester-1", "builder-1", "reviewer-1"]
    assert (result.shipped, result.stop_reason, result.status) == (True, "gates_pass", "passed")
    (check,) = result.security_checks
    assert (check["after"], check["vetoed_by"]) == ("builder-1", "none")
    assert (Path(result.run_dir) / "out" / "security-1.json").is_file()


def test_reviewer_veto_goes_to_the_fixer_then_both_gates_again(
    fake: Callable[[Script], None],
) -> None:
    script = Script(gate_results=[True, True], reviews=["veto", "approve"],
                    scanner_blocks=[False, False])
    fake(script)
    result = _run_c()
    assert result.sessions == [
        "planner-1", "tester-1", "builder-1", "reviewer-1", "fixer-1", "reviewer-2",
    ]
    assert (result.security_fixes, result.fix_attempts) == (1, 0)
    assert [c["vetoed_by"] for c in result.security_checks] == ["reviewer", "none"]
    assert result.security_checks[1]["after"] == "fixer-1"
    fixer_prompt = next(p for n, _, p in script.calls if n == "fixer-1")
    assert "CHECK-OWNERSHIP" in fixer_prompt and "builder-1 summary" in fixer_prompt
    assert result.shipped


def test_scanner_veto_is_attributed_and_the_reviewer_never_sees_it(
    fake: Callable[[Script], None],
) -> None:
    script = Script(gate_results=[True, True], reviews=["approve", "approve"],
                    scanner_blocks=[True, False])
    fake(script)
    result = _run_c()
    first, second = result.security_checks
    assert (first["vetoed_by"], first["scanner"]["blocking"]) == ("scanner", ["bandit:B608"])
    assert second["vetoed_by"] == "none"
    assert "B608" in next(p for n, _, p in script.calls if n == "fixer-1")
    for name, _, prompt in script.calls:
        if name.startswith("reviewer"):
            assert "B608" not in prompt and "SQL injection" not in prompt


def test_both_layers_vetoing_is_recorded_as_both(fake: Callable[[Script], None]) -> None:
    fake(Script(gate_results=[True, True], reviews=["veto", "approve"],
                scanner_blocks=[True, False]))
    result = _run_c()
    assert result.security_checks[0]["vetoed_by"] == "both"


def test_security_fix_that_breaks_tests_goes_through_the_test_gate_first(
    fake: Callable[[Script], None],
) -> None:
    script = Script(gate_results=[True, False, True], reviews=["veto", "approve"],
                    scanner_blocks=[False, False])
    fake(script)
    result = _run_c()
    assert result.sessions == [
        "planner-1", "tester-1", "builder-1", "reviewer-1", "fixer-1", "fixer-2",
        "reviewer-2",
    ]
    assert (result.security_fixes, result.fix_attempts) == (1, 1)
    assert "assert 200 == 201" in next(p for n, _, p in script.calls if n == "fixer-2")
    assert result.security_checks[-1]["after"] == "fixer-2"
    assert result.shipped


def test_veto_cap_ends_the_run(fake: Callable[[Script], None]) -> None:
    fake(Script(gate_results=[True] * 10, reviews=["veto"] * 10, scanner_blocks=[False] * 10))
    result = _run_c()
    assert result.security_fixes == 2
    assert [s for s in result.sessions if s.startswith("reviewer")] == [
        "reviewer-1", "reviewer-2", "reviewer-3",
    ]
    assert (result.shipped, result.stop_reason, result.status) == (False, "veto_cap", "failed")


def test_missing_review_fails_closed(fake: Callable[[Script], None]) -> None:
    fake(Script(gate_results=[True], reviews=["none"], scanner_blocks=[False]))
    result = _run_c()
    assert (result.shipped, result.stop_reason) == (False, "reviewer_failed")
    assert result.security_checks == []


def test_spec_veto_has_the_tester_rewrite_tests_before_the_fix(
    fake: Callable[[Script], None],
) -> None:
    script = Script(gate_results=[True, True], reviews=["spec_veto", "approve"],
                    scanner_blocks=[False, False])
    fake(script)
    result = _run_c()
    assert result.sessions == [
        "planner-1", "tester-1", "builder-1", "reviewer-1", "tester-2", "fixer-1", "reviewer-2",
    ]
    assert (result.shipped, result.stop_reason) == (True, "gates_pass")
    assert result.spec_amendments == [RULE]
    prompts = {name: (workspace, prompt) for name, workspace, prompt in script.calls}

    # The tester gets the rule, in its own repo, and nothing that points at the code.
    workspace, tester_prompt = prompts["tester-2"]
    assert workspace.name == "tester-repo"
    assert RULE in tester_prompt
    assert "Any member can label any issue" not in tester_prompt
    assert "CHECK-OWNERSHIP" not in tester_prompt
    synced = Path(result.run_dir) / "repo" / "tests" / "test_labels.py"
    assert synced.read_text(encoding="utf-8") == "# written by tester-2\n"

    # The fixer and the next review hold the change to the amended spec.
    assert RULE in prompts["fixer-1"][1] and "CHECK-OWNERSHIP" in prompts["fixer-1"][1]
    assert RULE in prompts["reviewer-2"][1]
    saved = Path(result.run_dir) / "out" / pipeline.AMENDMENTS_FILE
    assert json.loads(saved.read_text(encoding="utf-8")) == [RULE]


def test_a_repeated_spec_change_does_not_rewrite_the_tests_again(
    fake: Callable[[Script], None],
) -> None:
    script = Script(
        gate_results=[True, True, True], reviews=["spec_veto", "spec_veto", "approve"],
        scanner_blocks=[False, False, False],
    )
    fake(script)
    result = _run_c()
    assert [s for s in result.sessions if s.startswith("tester")] == ["tester-1", "tester-2"]
    assert result.spec_amendments == [RULE]
    assert result.shipped


def test_a_code_only_veto_leaves_the_tests_alone(fake: Callable[[Script], None]) -> None:
    script = Script(gate_results=[True, True], reviews=["veto", "approve"],
                    scanner_blocks=[False, False])
    fake(script)
    result = _run_c()
    assert "tester-2" not in result.sessions
    assert result.spec_amendments == []
