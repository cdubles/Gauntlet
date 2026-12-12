from pathlib import Path

import pytest

from gauntlet.evals.tasks import TASKS_DIR, TaskError, load_task, load_tasks

VALID_TOML = """
id = "{id}"
language = "python"
kind = "{kind}"
fixture = "python-api"
request = "Do the thing."
"""


def make_task(root: Path, task_id: str = "demo", kind: str = "feature") -> Path:
    folder = root / task_id
    (folder / "hidden_tests").mkdir(parents=True)
    (folder / "hidden_tests" / "test_demo.py").write_text("", encoding="utf-8")
    (folder / "reference.patch").write_text("", encoding="utf-8")
    (folder / "task.toml").write_text(VALID_TOML.format(id=task_id, kind=kind), encoding="utf-8")
    return folder


def test_real_tasks_load() -> None:
    tasks = load_tasks(TASKS_DIR)
    assert "py-issue-labels" in [t.id for t in tasks]
    labels = next(t for t in tasks if t.id == "py-issue-labels")
    assert labels.fixture_dir.is_dir()
    assert labels.setup_patch is None


def test_valid_task_loads(tmp_path: Path) -> None:
    task = load_task(make_task(tmp_path))
    assert task.id == "demo"
    assert task.hidden_tests_dir == tmp_path / "demo" / "hidden_tests"


def test_id_must_match_folder(tmp_path: Path) -> None:
    folder = make_task(tmp_path)
    renamed = folder.rename(tmp_path / "other")
    with pytest.raises(TaskError, match="does not match folder name"):
        load_task(renamed)


def test_missing_reference_patch_is_an_error(tmp_path: Path) -> None:
    folder = make_task(tmp_path)
    (folder / "reference.patch").unlink()
    with pytest.raises(TaskError, match="missing reference.patch"):
        load_task(folder)


def test_seeded_vuln_needs_vuln_check(tmp_path: Path) -> None:
    with pytest.raises(TaskError, match="vuln_check"):
        load_task(make_task(tmp_path, kind="seeded_vuln"))


def test_unknown_fields_are_rejected(tmp_path: Path) -> None:
    folder = make_task(tmp_path)
    with (folder / "task.toml").open("a", encoding="utf-8") as f:
        f.write('surprise = "field"\n')
    with pytest.raises(ValueError, match="surprise"):
        load_task(folder)
