"""Check that an eval task is well-formed: unsolved at the start, solvable by its reference.

For each task:
1. Copy the fixture into a fresh git repo and apply setup.patch, if any.
2. The hidden tests must fail there (otherwise the task is already solved).
3. Apply reference.patch. The repo's own tests and the hidden tests must all pass.

Scoring is the same code path a real run uses (gauntlet.evals.scoring).
"""

from dataclasses import dataclass, field

from gauntlet import config
from gauntlet.adapters import get_adapter
from gauntlet.evals.scoring import run_hidden_tests, run_own_tests
from gauntlet.evals.tasks import EvalTask
from gauntlet.sandbox.worktree import RepoError, apply_patch, create_run_repo

VALIDATE_ROOT = config.REPO_ROOT / "runs" / "validate"


@dataclass
class Validation:
    task_id: str
    passed: bool = True
    steps: list[str] = field(default_factory=list)

    def ok(self, message: str) -> None:
        self.steps.append(f"ok    {message}")

    def fail(self, message: str) -> None:
        self.passed = False
        self.steps.append(f"FAIL  {message}")


def validate_task(task: EvalTask) -> Validation:
    report = Validation(task.id)
    try:
        adapter = get_adapter(task.language)
    except ValueError as exc:
        report.fail(str(exc))
        return report

    repo = VALIDATE_ROOT / task.id
    try:
        create_run_repo(task.fixture_dir, repo, task.setup_patch)
    except RepoError as exc:
        report.fail(str(exc))
        return report

    before = run_hidden_tests(task, repo, adapter)
    if before.passed:
        report.fail(f"hidden tests already pass before any change ({before.summary})")
    else:
        report.ok(f"hidden tests fail at the start ({before.summary})")

    try:
        apply_patch(repo, task.reference_patch)
    except RepoError as exc:
        report.fail(str(exc))
        return report
    report.ok("reference.patch applies")

    own = run_own_tests(repo, adapter)
    if own.passed:
        report.ok(f"repo tests pass with the reference ({own.summary})")
    else:
        report.fail(f"repo tests fail with the reference ({own.summary})")

    after = run_hidden_tests(task, repo, adapter)
    if after.passed:
        report.ok(f"hidden tests pass with the reference ({after.summary})")
    else:
        report.fail(f"hidden tests fail with the reference ({after.summary})")
    return report
