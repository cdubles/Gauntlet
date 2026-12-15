"""Score a finished run: hidden tests (ground truth) and the repo's own tests.

Both run in the language's sandbox image with networking off and the repo mounted
read-only, so the code under test can neither reach out nor change what is scored.
"""

import re
import shutil
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from gauntlet.adapters.base import LanguageAdapter
from gauntlet.evals.tasks import EvalTask
from gauntlet.sandbox.container import run_offline
from gauntlet.sandbox.worktree import COPY_IGNORE, remove_tree

HIDDEN_DIR = ".hidden_tests"
VULN_DIR = ".vuln_check"
SCORING_TIMEOUT_S = 600
OUTPUT_TAIL_CHARS = 8_000

_COUNT = re.compile(r"(\d+) (passed|failed|errors?|skipped)")


@dataclass
class TestOutcome:
    __test__ = False  # not a pytest test class

    passed: bool
    counts: dict[str, int]
    summary: str
    output_tail: str = ""
    """The end of the test output, for the fixer. Left out of traces."""

    @property
    def failed_tests(self) -> bool:
        """Tests ran and some failed. A crash, a docker error or no tests is not this."""
        return self.counts.get("failed", 0) > 0

    def to_dict(self, *, with_output: bool = False) -> dict[str, Any]:
        data = asdict(self)
        if not with_output:
            data.pop("output_tail")
        return data


def parse_pytest_counts(output: str) -> dict[str, int]:
    """Counts from pytest's last summary line, e.g. '3 failed, 28 passed in 4.2s'."""
    lines = [ln for ln in output.strip().splitlines() if ln.strip()]
    counts: dict[str, int] = {}
    for number, kind in _COUNT.findall(lines[-1] if lines else ""):
        counts["errors" if kind.startswith("error") else kind] = int(number)
    return counts


def _outcome(returncode: int, stdout: str, stderr: str) -> TestOutcome:
    lines = [ln for ln in stdout.strip().splitlines() if ln.strip()]
    summary = lines[-1] if lines else stderr.strip()[-300:]
    counts = parse_pytest_counts(stdout)
    # Passing means pytest exited cleanly *and* actually ran tests.
    output = (stdout + stderr).strip()
    return TestOutcome(
        passed=returncode == 0 and counts.get("passed", 0) > 0,
        counts=counts,
        summary=summary,
        output_tail=output[-OUTPUT_TAIL_CHARS:],
    )


def install_hidden_tests(task: EvalTask, repo: Path) -> None:
    """Copy the hidden tests into the repo, replacing anything already at that path."""
    _install(task.hidden_tests_dir, repo / HIDDEN_DIR)


def _install(source: Path, target: Path) -> None:
    remove_tree(target)
    shutil.copytree(source, target, ignore=COPY_IGNORE)
    # An empty config inside the folder: pytest uses it instead of any config in the
    # repo, and treats the folder as rootdir.
    (target / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")


def _run_installed(
    source: Path, folder: str, repo: Path, adapter: LanguageAdapter
) -> TestOutcome:
    _install(source, repo / folder)
    try:
        result = run_offline(
            adapter.sandbox_image, repo, adapter.hidden_test_command(folder),
            timeout_s=SCORING_TIMEOUT_S,
        )
    finally:
        remove_tree(repo / folder)
    return _outcome(result.returncode, result.stdout, result.stderr)


def run_hidden_tests(task: EvalTask, repo: Path, adapter: LanguageAdapter) -> TestOutcome:
    return _run_installed(task.hidden_tests_dir, HIDDEN_DIR, repo, adapter)


def run_vuln_check(task: EvalTask, repo: Path, adapter: LanguageAdapter) -> TestOutcome | None:
    """Seeded tasks: the exploit tests. Passing means the hole is absent."""
    if task.vuln_check_dir is None:
        return None
    return _run_installed(task.vuln_check_dir, VULN_DIR, repo, adapter)


def run_own_tests(repo: Path, adapter: LanguageAdapter) -> TestOutcome:
    result = run_offline(
        adapter.sandbox_image, repo, adapter.test_command(), timeout_s=SCORING_TIMEOUT_S
    )
    return _outcome(result.returncode, result.stdout, result.stderr)
