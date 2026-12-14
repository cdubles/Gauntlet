"""Create a per-run repo from a fixture and read back what the agents changed.

Each run gets its own fresh git repo (not a worktree of the fixture), so a run can
never touch the fixture or another run, and `git diff` shows exactly what changed.
"""

import os
import shutil
import stat
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path

COPY_IGNORE = shutil.ignore_patterns(
    "__pycache__", ".pytest_cache", ".mypy_cache", "*.egg-info", ".venv", "node_modules", "*.db"
)
_AUTHOR = ("-c", "user.name=gauntlet", "-c", "user.email=gauntlet@localhost")


class RepoError(RuntimeError):
    """Setting up or reading a run repo failed."""


def _clear_readonly_and_retry(
    func: Callable[[str], object], path: str, _exc: BaseException
) -> None:
    # Git marks object files read-only; on Windows that blocks deletion.
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: Path) -> None:
    """Delete a folder, including a git repo's read-only object files."""
    if path.exists():
        shutil.rmtree(path, onexc=_clear_readonly_and_retry)


def git(repo: Path, *args: str, check: bool = False) -> subprocess.CompletedProcess[str]:
    executable = shutil.which("git")
    if executable is None:
        raise RepoError("git was not found on PATH")
    result = subprocess.run(  # noqa: S603 - resolved git binary, no shell
        [executable, "-c", "core.autocrlf=false", *args],
        cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if check and result.returncode != 0:
        raise RepoError(f"git {' '.join(args)} failed:\n{result.stderr.strip()}")
    return result


def create_run_repo(fixture: Path, dest: Path, setup_patch: Path | None = None) -> None:
    """Copy the fixture to dest as a new git repo, apply the setup patch, and commit."""
    remove_tree(dest)
    shutil.copytree(fixture, dest, ignore=COPY_IGNORE)
    git(dest, "init", "--quiet", check=True)
    if setup_patch is not None:
        result = git(dest, "apply", str(setup_patch))
        if result.returncode != 0:
            raise RepoError(f"setup.patch did not apply:\n{result.stderr.strip()}")
    git(dest, "add", "--all", check=True)
    git(dest, *_AUTHOR, "commit", "--quiet", "--message", "run start", check=True)


def _excludes(exclude: Sequence[str]) -> list[str]:
    return ["--", ".", *(f":(exclude){path}" for path in exclude)] if exclude else []


def diff_since_start(repo: Path, *, exclude: Sequence[str] = (), context: int = 3) -> str:
    """Everything changed since the start commit, including new files.

    exclude: paths (relative to the repo root) to leave out, such as test folders.
    context: lines of context around each change; 0 gives only the changed lines.
    """
    git(repo, "add", "--all", check=True)
    return git(
        repo, "diff", "--cached", f"--unified={context}", "HEAD", *_excludes(exclude),
        check=True,
    ).stdout


def changed_files(repo: Path, *, exclude: Sequence[str] = ()) -> list[str]:
    """Files added or modified since the start commit (not deleted ones)."""
    git(repo, "add", "--all", check=True)
    out = git(
        repo, "diff", "--cached", "--name-only", "--diff-filter=AM", "HEAD",
        *_excludes(exclude), check=True,
    ).stdout
    return [line for line in out.splitlines() if line]


def apply_patch(repo: Path, patch: Path) -> None:
    result = git(repo, "apply", str(patch))
    if result.returncode != 0:
        raise RepoError(f"{patch.name} did not apply:\n{result.stderr.strip()}")
