"""Check that an eval task is well-formed: unsolved at the start, solvable by its reference.

For each task:
1. Copy the fixture into a fresh git repo and apply setup.patch, if any.
2. The hidden tests must fail there (otherwise the task is already solved).
3. Apply reference.patch. The fixture's own tests and the hidden tests must all pass.

Tests run in the sandbox image with networking off and the repo mounted read-only.
"""

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from gauntlet import config
from gauntlet.evals.tasks import EvalTask
from gauntlet.sandbox.container import docker

HIDDEN_TESTS_MOUNT = ".hidden_tests"
VALIDATE_ROOT = config.REPO_ROOT / "runs" / "validate"

_COPY_IGNORE = shutil.ignore_patterns(
    "__pycache__", ".pytest_cache", ".mypy_cache", "*.egg-info", ".venv", "*.db"
)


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


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    git = shutil.which("git")
    if git is None:
        raise RuntimeError("git was not found on PATH")
    return subprocess.run(  # noqa: S603 - resolved git binary, no shell
        [git, "-c", "core.autocrlf=false", *args],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def prepare_repo(task: EvalTask, repo: Path) -> None:
    """Copy the fixture into repo as a fresh git repo and apply the task's setup patch."""
    if repo.exists():
        shutil.rmtree(repo)
    shutil.copytree(task.fixture_dir, repo, ignore=_COPY_IGNORE)
    _git(repo, "init", "--quiet")
    if task.setup_patch is not None:
        result = _git(repo, "apply", str(task.setup_patch))
        if result.returncode != 0:
            raise RuntimeError(f"setup.patch did not apply:\n{result.stderr}")
    _git(repo, "add", "--all")
    _git(
        repo, "-c", "user.name=gauntlet", "-c", "user.email=gauntlet@localhost",
        "commit", "--quiet", "--message", "task start",
    )


def run_python_tests(repo: Path, test_path: str) -> subprocess.CompletedProcess[str]:
    """Run pytest on a path inside repo, in the sandbox image, offline and read-only."""
    return docker(
        "run", "--rm",
        "--network", "none",
        "--cap-drop", "ALL",
        "--security-opt", "no-new-privileges",
        "--volume", f"{repo.resolve()}:/workspace:ro",
        "--workdir", "/workspace",
        config.SANDBOX_PYTHON_IMAGE,
        "python", "-m", "pytest", "-q", "-p", "no:cacheprovider", test_path,
        check=False,
    )


def _summary(result: subprocess.CompletedProcess[str]) -> str:
    lines = [ln for ln in result.stdout.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else result.stderr.strip()[-300:]


def validate_task(task: EvalTask) -> Validation:
    report = Validation(task.id)
    if task.language != "python":
        report.fail(f"validation for {task.language} is not implemented yet")
        return report

    repo = VALIDATE_ROOT / task.id
    prepare_repo(task, repo)
    shutil.copytree(task.hidden_tests_dir, repo / HIDDEN_TESTS_MOUNT, ignore=_COPY_IGNORE)

    before = run_python_tests(repo, HIDDEN_TESTS_MOUNT)
    if before.returncode == 0:
        report.fail(f"hidden tests already pass before any change ({_summary(before)})")
    else:
        report.ok(f"hidden tests fail at the start ({_summary(before)})")

    applied = _git(repo, "apply", str(task.reference_patch))
    if applied.returncode != 0:
        report.fail(f"reference.patch did not apply: {applied.stderr.strip()}")
        return report
    report.ok("reference.patch applies")

    own = run_python_tests(repo, "tests")
    if own.returncode == 0:
        report.ok(f"fixture tests pass with the reference ({_summary(own)})")
    else:
        report.fail(f"fixture tests fail with the reference ({_summary(own)})")

    after = run_python_tests(repo, HIDDEN_TESTS_MOUNT)
    if after.returncode == 0:
        report.ok(f"hidden tests pass with the reference ({_summary(after)})")
    else:
        report.fail(f"hidden tests fail with the reference ({_summary(after)})")
    return report
