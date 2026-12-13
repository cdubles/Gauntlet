import json
from pathlib import Path

from gauntlet.adapters import get_adapter
from gauntlet.agents import roles
from gauntlet.tools import handoff
from gauntlet.tools.paths import PathDenied, PathPolicy

SPEC = {
    "summary": "Add labels.",
    "interface": [{"name": "POST /issues/{id}/labels", "contract": "201 with labels."}],
    "acceptance_criteria": [
        {"id": "AC1", "text": "Adding a label returns 201."},
        {"id": "AC2", "text": "Bad names return 422."},
    ],
}


def test_valid_spec_is_written(tmp_path: Path) -> None:
    result = handoff.submit_spec(tmp_path, json.dumps(SPEC))
    assert not result.is_error
    spec = handoff.load_spec(tmp_path)
    assert spec is not None and [c.id for c in spec.acceptance_criteria] == ["AC1", "AC2"]


def test_invalid_spec_reports_errors_and_writes_nothing(tmp_path: Path) -> None:
    bad = dict(SPEC, acceptance_criteria=[{"id": "criterion one", "text": "x"}])
    result = handoff.submit_spec(tmp_path, json.dumps(bad))
    assert result.is_error
    assert "acceptance_criteria.0.id" in result.text
    assert handoff.load_spec(tmp_path) is None


def test_duplicate_criterion_ids_are_rejected(tmp_path: Path) -> None:
    dup = dict(SPEC, acceptance_criteria=[{"id": "AC1", "text": "a"}, {"id": "AC1", "text": "b"}])
    assert handoff.submit_spec(tmp_path, json.dumps(dup)).is_error


def test_spec_rejects_unknown_fields_and_bad_json(tmp_path: Path) -> None:
    assert handoff.submit_spec(tmp_path, json.dumps(dict(SPEC, extra=1))).is_error
    assert handoff.submit_spec(tmp_path, "{not json").is_error


def test_disputes_and_resolutions_are_numbered(tmp_path: Path) -> None:
    dispute = {
        "test_file": "tests/t.py", "test_name": "test_a", "criterion_id": None,
        "spec_quote": "201", "reason": "expects 200",
    }
    assert not handoff.file_test_dispute(tmp_path, dispute).is_error
    assert not handoff.file_test_dispute(tmp_path, dict(dispute, test_name="test_b")).is_error
    assert [d.test_name for d in handoff.load_disputes(tmp_path)] == ["test_a", "test_b"]

    assert handoff.submit_resolution(tmp_path, {"test_file": "x", "test_name": "y",
                                                "verdict": "maybe", "reason": "r"}).is_error
    resolution = {"test_file": "tests/t.py", "test_name": "test_a", "verdict": "upheld",
                  "reason": "spec says 201"}
    assert not handoff.submit_resolution(tmp_path, resolution).is_error
    assert handoff.load_resolutions(tmp_path)[0].verdict == "upheld"


def _policy(role_factory: object, root: Path) -> PathPolicy:
    role = role_factory(get_adapter("python"))  # type: ignore[operator]
    return PathPolicy(root=root, writable=role.writable, read_only=role.read_only)


def test_role_write_permissions(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "tests").mkdir()

    tester_policy = _policy(roles.tester, tmp_path)
    tester_policy.check_write("tests/test_new.py")
    builder_policy = _policy(roles.builder, tmp_path)
    builder_policy.check_write("app/new.py")
    planner_policy = _policy(roles.planner, tmp_path)

    for policy, path in [
        (tester_policy, "app/main.py"),
        (builder_policy, "tests/test_new.py"),
        (planner_policy, "app/main.py"),
        (planner_policy, "tests/test_new.py"),
    ]:
        try:
            policy.check_write(path)
        except PathDenied:
            continue
        raise AssertionError(f"{path} should not be writable")


def test_role_tools() -> None:
    adapter = get_adapter("python")
    assert "submit_spec" in roles.planner(adapter).tools
    assert "write_file" not in roles.planner(adapter).tools
    assert "run_typecheck" not in roles.tester(adapter).tools
    assert "file_test_dispute" in roles.builder(adapter).tools
    assert "submit_spec" not in roles.builder(adapter).tools
