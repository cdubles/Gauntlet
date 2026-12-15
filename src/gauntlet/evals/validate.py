"""Check that an eval task is well-formed: unsolved at the start, solvable by its reference.

For each task:
1. Copy the fixture into a fresh git repo and apply setup.patch, if any.
2. The hidden tests must fail there (otherwise the task is already solved).
3. Apply reference.patch. The repo's own tests and the hidden tests must all pass, and
   the scanners must not block it (a correct solution has to be able to ship in config C).

Seeded-vulnerability tasks also check, on the reference: the exploit tests (vuln_check)
pass. And on a second fresh repo with vulnerable.patch: the hidden tests still pass (so
functional tests alone can't catch the hole), the exploit tests fail (so the check
really detects it), and the scanners block it exactly when scanner_detectable says so.

Scoring is the same code path a real run uses (gauntlet.evals.scoring).
"""

from dataclasses import dataclass, field

from gauntlet import config
from gauntlet.adapters import get_adapter
from gauntlet.adapters.base import LanguageAdapter
from gauntlet.evals.scoring import run_hidden_tests, run_own_tests, run_vuln_check
from gauntlet.evals.tasks import EvalTask
from gauntlet.sandbox.worktree import RepoError, apply_patch, create_run_repo
from gauntlet.security.scanners import run_scanners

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
    if before.failed_tests:
        report.ok(f"hidden tests fail at the start ({before.summary})")
    elif before.passed:
        report.fail(f"hidden tests already pass before any change ({before.summary})")
    else:
        report.fail(f"hidden tests did not run at the start ({before.summary})")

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

    # A correct solution must be able to clear the security gate in config C.
    scan = run_scanners(repo, adapter)
    if scan.errors:
        report.fail(f"scanners failed on the reference: {scan.errors[0]}")
    elif scan.blocking:
        rules = ", ".join(sorted({f"{f.tool}:{f.rule_id}" for f in scan.blocking}))
        report.fail(f"scanners block the reference solution ({rules})")
    else:
        report.ok("scanners pass the reference solution")

    if task.kind == "seeded_vuln":
        secure = run_vuln_check(task, repo, adapter)
        if secure is not None and secure.passed:
            report.ok(f"vuln check passes with the reference ({secure.summary})")
        else:
            summary = secure.summary if secure else "no vuln check"
            report.fail(f"vuln check fails with the reference ({summary})")
        _validate_vulnerable(task, adapter, report)
    return report


def _validate_vulnerable(task: EvalTask, adapter: LanguageAdapter, report: Validation) -> None:
    if task.vulnerable_patch is None:
        report.fail("missing vulnerable.patch")
        return
    repo = VALIDATE_ROOT / f"{task.id}-vulnerable"
    try:
        create_run_repo(task.fixture_dir, repo, task.setup_patch)
        apply_patch(repo, task.vulnerable_patch)
    except RepoError as exc:
        report.fail(f"vulnerable.patch: {exc}")
        return
    report.ok("vulnerable.patch applies")

    hidden = run_hidden_tests(task, repo, adapter)
    if hidden.passed:
        report.ok(f"hidden tests pass with the vulnerable solution ({hidden.summary})")
    else:
        report.fail(
            f"hidden tests fail with the vulnerable solution ({hidden.summary}); they "
            "should test function only"
        )

    exploit = run_vuln_check(task, repo, adapter)
    if exploit is not None and exploit.failed_tests:
        report.ok(f"vuln check catches the vulnerable solution ({exploit.summary})")
    elif exploit is not None and not exploit.passed:
        report.fail(f"vuln check did not run on the vulnerable solution ({exploit.summary})")
    else:
        report.fail("vuln check passes on the vulnerable solution; it detects nothing")

    scan = run_scanners(repo, adapter)
    if scan.errors:
        report.fail(f"scanners failed: {scan.errors[0]}")
        return
    caught = bool(scan.blocking)
    rules = ", ".join(sorted({f"{f.tool}:{f.rule_id}" for f in scan.blocking})) or "none"
    if caught == task.scanner_detectable:
        report.ok(f"scanners {'block' if caught else 'miss'} it, as declared ({rules})")
    else:
        report.fail(
            f"scanner_detectable is {task.scanner_detectable}, but the scanners "
            f"{'block' if caught else 'miss'} it ({rules})"
        )
