from pathlib import Path

from gauntlet.evals.scoring import _outcome, parse_pytest_counts
from gauntlet.sandbox.worktree import create_run_repo, diff_since_start
from gauntlet.tracing.writer import TraceWriter, read_trace


def test_trace_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "out" / "trace.jsonl"
    writer = TraceWriter(path, run_id="r1", task_id="t1", config="A")
    writer.emit("orchestrator", "start", data={"budget_usd": 2.0})
    writer.emit("single", "tool_call", tool_name="read_file", duration_ms=5)
    writer.emit("single", "end", cost_usd=0.42, tokens_in=100, tokens_out=50)

    events = read_trace(path)
    assert [e.event_type for e in events] == ["start", "tool_call", "end"]
    assert events[1].tool_name == "read_file"
    assert events[2].cost_usd == 0.42
    assert all(e.run_id == "r1" and e.config == "A" for e in events)
    # Unset fields are left out of the file to keep lines short.
    assert '"tokens_in"' not in path.read_text(encoding="utf-8").splitlines()[0]


def test_parse_pytest_counts() -> None:
    assert parse_pytest_counts("...\n31 passed in 4.23s\n") == {"passed": 31}
    assert parse_pytest_counts("x\n3 failed, 28 passed, 1 error in 2s") == {
        "failed": 3, "passed": 28, "errors": 1,
    }
    assert parse_pytest_counts("no tests ran in 0.01s") == {}
    assert parse_pytest_counts("") == {}


def test_only_real_test_failures_count_as_failing() -> None:
    ran = _outcome(1, "F.\n1 failed, 1 passed in 0.1s\n", "")
    assert ran.failed_tests and not ran.passed
    # A container that never started is not a failing test suite.
    crashed = _outcome(125, "", "docker: error during connect")
    assert not crashed.failed_tests and not crashed.passed
    collection_error = _outcome(2, "1 error in 0.1s\n", "")
    assert not collection_error.failed_tests


def test_run_repo_diff_includes_new_and_changed_files(tmp_path: Path) -> None:
    fixture = tmp_path / "fixture"
    (fixture / "app").mkdir(parents=True)
    (fixture / "app" / "main.py").write_text("x = 1\n", encoding="utf-8")
    (fixture / "app" / "__pycache__").mkdir()
    (fixture / "app" / "__pycache__" / "junk.pyc").write_bytes(b"\x00")

    repo = tmp_path / "run" / "repo"
    create_run_repo(fixture, repo)
    assert not (repo / "app" / "__pycache__").exists()
    assert diff_since_start(repo) == ""

    (repo / "app" / "main.py").write_text("x = 2\n", encoding="utf-8")
    (repo / "app" / "new.py").write_text("y = 1\n", encoding="utf-8")
    diff = diff_since_start(repo)
    assert "+x = 2" in diff
    assert "app/new.py" in diff
