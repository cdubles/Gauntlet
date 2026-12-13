import os
from pathlib import Path

import pytest

from gauntlet.tools import files
from gauntlet.tools.commands import command_env
from gauntlet.tools.paths import PathDenied, PathPolicy


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "app").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / ".git").mkdir()
    (root / "app" / "main.py").write_text("print('hi')\n", encoding="utf-8", newline="\n")
    (root / "tests" / "test_main.py").write_text("", encoding="utf-8", newline="\n")
    (root / ".git" / "config").write_text("secret", encoding="utf-8", newline="\n")
    (root / ".env").write_text("ANTHROPIC_API_KEY=x", encoding="utf-8", newline="\n")
    (root / "README.md").write_text("readme", encoding="utf-8", newline="\n")
    return root


@pytest.fixture
def builder(repo: Path) -> PathPolicy:
    """Like the builder role: may write anywhere except tests/."""
    return PathPolicy(root=repo, writable=("",), read_only=("tests",))


# Path policy


@pytest.mark.parametrize(
    "path",
    ["../outside.txt", "app/../../outside.txt", "/etc/passwd", "C:/Windows/win.ini", ""],
)
def test_paths_outside_the_repo_are_denied(builder: PathPolicy, path: str) -> None:
    with pytest.raises(PathDenied):
        builder.check_read(path)


@pytest.mark.parametrize(
    "path", [".git/config", ".env", ".env.local", "app/.env", ".hidden_tests/test_x.py"]
)
def test_protected_paths_are_denied(builder: PathPolicy, path: str) -> None:
    with pytest.raises(PathDenied, match="protected"):
        builder.check_read(path)
    with pytest.raises(PathDenied):
        builder.check_write(path)


def test_dot_dot_inside_the_repo_resolves(builder: PathPolicy, repo: Path) -> None:
    assert builder.check_read("tests/../app/main.py") == (repo / "app" / "main.py").resolve()


def test_read_only_prefix_blocks_writes_but_not_reads(builder: PathPolicy) -> None:
    builder.check_read("tests/test_main.py")
    with pytest.raises(PathDenied, match="read-only"):
        builder.check_write("tests/test_main.py")
    with pytest.raises(PathDenied, match="read-only"):
        builder.check_write("tests/new_test.py")


def test_writable_prefix_limits_writes(repo: Path) -> None:
    tester = PathPolicy(root=repo, writable=("tests",))
    tester.check_write("tests/test_new.py")
    with pytest.raises(PathDenied, match="may not write"):
        tester.check_write("app/main.py")
    with pytest.raises(PathDenied, match="may not write"):
        tester.check_write("tests_evil/x.py")  # a prefix match on the name is not enough


def test_symlink_out_of_the_repo_is_denied(builder: PathPolicy, repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8", newline="\n")
    try:
        (repo / "app" / "link.txt").symlink_to(outside)
    except OSError:
        pytest.skip("creating symlinks is not permitted here")
    with pytest.raises(PathDenied, match="outside"):
        builder.check_read("app/link.txt")


# File tools


def test_list_files_hides_protected_paths(builder: PathPolicy) -> None:
    listed = files.list_files(builder).text.splitlines()
    assert "app/main.py" in listed
    assert "README.md" in listed
    assert not any(p.startswith(".git") or ".env" in p for p in listed)


def test_read_file(builder: PathPolicy) -> None:
    assert files.read_file(builder, "app/main.py").text == "print('hi')\n"
    assert files.read_file(builder, "app/missing.py").is_error
    assert files.read_file(builder, ".env").is_error


def test_write_file_creates_folders(builder: PathPolicy, repo: Path) -> None:
    result = files.write_file(builder, "app/routes/new.py", "x = 1\n")
    assert not result.is_error
    assert (repo / "app" / "routes" / "new.py").read_text(encoding="utf-8") == "x = 1\n"


def test_write_file_respects_policy(builder: PathPolicy, repo: Path) -> None:
    assert files.write_file(builder, "tests/test_main.py", "hacked").is_error
    assert (repo / "tests" / "test_main.py").read_text(encoding="utf-8") == ""


def test_edit_file_requires_exactly_one_match(builder: PathPolicy, repo: Path) -> None:
    (repo / "app" / "dup.py").write_text("a\na\n", encoding="utf-8", newline="\n")
    assert files.edit_file(builder, "app/dup.py", "a", "b").is_error
    assert files.edit_file(builder, "app/main.py", "nothere", "b").is_error
    assert not files.edit_file(builder, "app/main.py", "'hi'", "'bye'").is_error
    assert (repo / "app" / "main.py").read_text(encoding="utf-8") == "print('bye')\n"


# Commands


def test_command_env_never_carries_the_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("SOME_OTHER_SECRET", "x")
    env = command_env()
    assert "ANTHROPIC_API_KEY" not in env
    assert "SOME_OTHER_SECRET" not in env
    assert env["PATH"] == os.environ["PATH"]
