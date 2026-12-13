"""run_tests and run_typecheck, backed by the language adapter."""

import os
import shutil
import subprocess
from collections.abc import Sequence
from pathlib import Path

from gauntlet.tools.files import ToolResult

MAX_OUTPUT_CHARS = 12_000
COMMAND_TIMEOUT_S = 300

# Only these variables reach commands the agent triggers. In particular the API key
# never does, so code or tests the agent writes cannot read it.
_PASSED_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TZ", "PYTHONDONTWRITEBYTECODE")


def command_env() -> dict[str, str]:
    env = {name: os.environ[name] for name in _PASSED_ENV if name in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def run_command(argv: Sequence[str], cwd: Path, timeout_s: int = COMMAND_TIMEOUT_S) -> ToolResult:
    """Run a fixed adapter command and report its exit code and the end of its output."""
    executable = shutil.which(argv[0])
    if executable is None:
        return ToolResult(f"{argv[0]}: not found", is_error=True)
    try:
        result = subprocess.run(  # noqa: S603 - argv comes from the adapter, not the agent
            [executable, *argv[1:]],
            cwd=cwd, env=command_env(), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout_s,
        )
    except subprocess.TimeoutExpired:
        return ToolResult(f"timed out after {timeout_s}s", is_error=True)

    output = (result.stdout + result.stderr).strip()
    if len(output) > MAX_OUTPUT_CHARS:
        output = "... (output truncated)\n" + output[-MAX_OUTPUT_CHARS:]
    status = "passed" if result.returncode == 0 else f"failed (exit code {result.returncode})"
    # A failing command is a normal result for the agent to act on, not a tool error.
    return ToolResult(f"{status}\n\n{output}")
