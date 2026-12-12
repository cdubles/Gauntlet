from typer.testing import CliRunner

from gauntlet import __version__
from gauntlet.cli import app

runner = CliRunner()


def test_version() -> None:
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert result.stdout.strip() == __version__


def test_run_is_not_implemented_yet() -> None:
    result = runner.invoke(app, ["run", "add an endpoint"])
    assert result.exit_code == 1
