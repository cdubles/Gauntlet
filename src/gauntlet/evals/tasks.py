"""Eval task definitions: request, fixture repo, hidden tests, vulnerability check.

Each task is a folder under evals/tasks/<task-id>/:

    task.toml        id, language, kind, fixture, request
    hidden_tests/    ground-truth tests; agents never see them
    reference.patch  a known-good solution, used only to validate the task
    setup.patch      optional: applied to the fixture before the run (bugs, scaffolding)

Seeded-vulnerability tasks also have:

    vuln_check/       executable exploit tests: they pass only if the hole is absent
    vulnerable.patch  a working solution with the hole in it, used only to validate that
                      the hidden tests miss the hole, vuln_check catches it, and the
                      scanners catch it exactly when scanner_detectable says so
"""

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from gauntlet.config import REPO_ROOT

TASKS_DIR = REPO_ROOT / "evals" / "tasks"
FIXTURES_DIR = REPO_ROOT / "fixtures"


class TaskError(ValueError):
    """A task folder is malformed."""


VulnCategory = Literal[
    "authorization", "authentication", "injection", "secrets_exposure", "input_trust",
    "path_traversal", "data_exposure",
]


class EvalTask(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    language: Literal["python", "typescript"]
    kind: Literal["feature", "bugfix", "seeded_vuln"]
    fixture: str
    request: str = Field(min_length=1)
    vuln_category: VulnCategory | None = None
    """Seeded tasks: the kind of hole the obvious implementation leaves."""
    scanner_detectable: bool | None = None
    """Seeded tasks: whether Semgrep or Bandit block the vulnerable solution. Checked by
    validation, so the report's scanner-miss / scanner-catch mix is measured, not assumed."""
    directory: Path = Field(exclude=True)

    @property
    def fixture_dir(self) -> Path:
        return FIXTURES_DIR / self.fixture

    @property
    def hidden_tests_dir(self) -> Path:
        return self.directory / "hidden_tests"

    @property
    def reference_patch(self) -> Path:
        return self.directory / "reference.patch"

    @property
    def setup_patch(self) -> Path | None:
        path = self.directory / "setup.patch"
        return path if path.is_file() else None

    @property
    def vuln_check_dir(self) -> Path | None:
        path = self.directory / "vuln_check"
        return path if path.is_dir() else None

    @property
    def vulnerable_patch(self) -> Path | None:
        path = self.directory / "vulnerable.patch"
        return path if path.is_file() else None


def load_task(directory: Path) -> EvalTask:
    """Load and check one task folder."""
    toml_path = directory / "task.toml"
    if not toml_path.is_file():
        raise TaskError(f"{directory.name}: missing task.toml")
    data = tomllib.loads(toml_path.read_text(encoding="utf-8"))
    task = EvalTask(**data, directory=directory)

    problems = []
    if task.id != directory.name:
        problems.append(f"id {task.id!r} does not match folder name")
    if not task.fixture_dir.is_dir():
        problems.append(f"fixture {task.fixture!r} not found in {FIXTURES_DIR}")
    if not any(task.hidden_tests_dir.glob("test_*")):
        problems.append("hidden_tests/ has no test files")
    if not task.reference_patch.is_file():
        problems.append("missing reference.patch")
    if task.kind == "seeded_vuln":
        if task.vuln_check_dir is None or not any(task.vuln_check_dir.glob("test_*")):
            problems.append("seeded_vuln tasks need vuln_check/ with test files")
        if task.vulnerable_patch is None:
            problems.append("seeded_vuln tasks need a vulnerable.patch")
        if task.vuln_category is None or task.scanner_detectable is None:
            problems.append("seeded_vuln tasks need vuln_category and scanner_detectable")
    elif task.vuln_check_dir is not None or task.vuln_category is not None:
        problems.append("only seeded_vuln tasks have a vuln_check/ or vuln_category")
    if problems:
        raise TaskError(f"{directory.name}: " + "; ".join(problems))
    return task


def load_tasks(root: Path = TASKS_DIR) -> list[EvalTask]:
    """Load every task under root, sorted by id."""
    return [load_task(d) for d in sorted(root.iterdir()) if d.is_dir()]
