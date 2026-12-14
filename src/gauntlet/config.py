"""Settings: model per role, budget caps, loop caps, concurrency limit."""

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]

# Docker resources.
PROXY_IMAGE = "gauntlet-egress-proxy"
SANDBOX_PYTHON_IMAGE = "gauntlet-sandbox-python"
PROXY_CONTAINER = "gauntlet-egress-proxy"
EGRESS_NETWORK = "gauntlet-egress"  # proxy only: has a route to the internet
SANDBOX_NETWORK = "gauntlet-sandbox"  # internal: no route out except the proxy
PROXY_ALIAS = "egress-proxy"
PROXY_PORT = 3128

# Cheapest model, used only for the sandbox smoke check.
SMOKE_MODEL = "claude-haiku-5-5"

# Model per role (docs/design-decisions.md section 7). Check names and prices before
# benchmark runs.
MODELS: dict[str, str] = {
    "single": "claude-sonnet-5-5",  # config A uses the builder's model
    "planner": "claude-haiku-5-5",
    "tester": "claude-sonnet-5-5",
    "builder": "claude-sonnet-5-5",
    "fixer": "claude-sonnet-5-5",
    "reviewer": "claude-opus-5-5",
}

# Per-run limits. Set the budget from measured runs (design-decisions.md section 3).
DEFAULT_RUN_BUDGET_USD = 2.00
DEFAULT_MAX_TURNS = 80
RUN_TIMEOUT_S = 30 * 60
SESSION_TIMEOUT_S = 15 * 60
MIN_SESSION_BUDGET_USD = 0.05
"""Don't start a session with less than this left in the run's budget."""

# Gauntlet loop caps (design-decisions.md "Plan fixes"): each is separate, and a run
# that reaches any of them ends as a failure.
MAX_FIX_ATTEMPTS = 3
MAX_DISPUTE_ROUNDS = 2
MAX_SECURITY_FIXES = 2
"""Config C: fixer sessions sent back after a security veto. The next veto ends the run."""

ROLE_MAX_TURNS: dict[str, int] = {
    "single": DEFAULT_MAX_TURNS,
    "planner": 30,
    "tester": 50,
    "builder": 80,
    "fixer": 50,
    "reviewer": 40,
}


def load_dotenv(path: Path = REPO_ROOT / ".env") -> None:
    """Load KEY=VALUE lines from a .env file into os.environ.

    Variables already set in the environment win. Blank lines and lines
    starting with # are ignored. Values are never logged.
    """
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and value and key not in os.environ:
            os.environ[key] = value
