"""Python adapter: pytest, mypy, Bandit."""

from pathlib import Path

from gauntlet import config


class PythonAdapter:
    name: str = "python"
    sandbox_image: str = config.SANDBOX_PYTHON_IMAGE
    test_dirs: tuple[str, ...] = ("tests",)
    prompt_hints: str = (
        "This is a Python 3.12 project. Tests use pytest and live in tests/. "
        "run_typecheck runs mypy; keep type hints on every function. "
        "Follow the conventions in the README and the existing code."
    )

    def detect(self, repo: Path) -> bool:
        return (repo / "pyproject.toml").is_file() or (repo / "requirements.txt").is_file()

    def test_command(self) -> list[str]:
        return ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", *self.test_dirs]

    def typecheck_command(self) -> list[str]:
        return ["python", "-m", "mypy"]

    def hidden_test_command(self, hidden_dir: str) -> list[str]:
        # -c points pytest at a config file inside hidden_dir, which also makes it the
        # rootdir, and --confcutdir stops conftest.py discovery there. Together they keep
        # any pytest.ini, pyproject settings or conftest.py written by the agent from
        # loading. `python -m` still puts the repo root on sys.path for imports.
        return [
            "python", "-m", "pytest", "-q", "-p", "no:cacheprovider",
            "-c", f"{hidden_dir}/pytest.ini",
            "--confcutdir", hidden_dir,
            hidden_dir,
        ]
