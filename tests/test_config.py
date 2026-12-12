from pathlib import Path

import pytest

from gauntlet.config import load_dotenv


def test_load_dotenv_sets_missing_and_keeps_existing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\n\nNEW_VAR='from file'\nEXISTING=from file\nEMPTY=\nnot a pair\n",
        encoding="utf-8",
    )
    monkeypatch.delenv("NEW_VAR", raising=False)
    monkeypatch.delenv("EMPTY", raising=False)
    monkeypatch.setenv("EXISTING", "from env")

    load_dotenv(env_file)

    import os

    assert os.environ["NEW_VAR"] == "from file"
    assert os.environ["EXISTING"] == "from env"
    assert "EMPTY" not in os.environ


def test_load_dotenv_missing_file_is_a_no_op(tmp_path: Path) -> None:
    load_dotenv(tmp_path / "nope.env")
