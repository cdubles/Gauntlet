"""Sandbox smoke check. Runs inside the sandbox container.

Proves three things, printing one JSON line per check:
1. A request to a non-allowlisted host through the proxy is refused.
2. There is no direct route out that bypasses the proxy.
3. An Agent SDK session reaches the model API through the proxy.

Exit code 0 only if all three pass.

Usage (inside the container): python -m gauntlet.sandbox.smoke <model>
"""

import asyncio
import json
import socket
import sys
import urllib.request
from typing import Any

BLOCKED_URL = "https://example.com/"
DIRECT_ADDRESS = ("1.1.1.1", 443)


def check_proxy_blocks_other_hosts() -> dict[str, Any]:
    name = "proxy_blocks_other_hosts"
    try:
        urllib.request.urlopen(BLOCKED_URL, timeout=10)  # noqa: S310 - fixed https URL
    except OSError as exc:
        return {"check": name, "passed": True, "detail": f"refused: {exc}"}
    return {"check": name, "passed": False, "detail": f"{BLOCKED_URL} was reachable"}


def check_no_direct_route() -> dict[str, Any]:
    name = "no_direct_route"
    try:
        socket.create_connection(DIRECT_ADDRESS, timeout=5).close()
    except OSError as exc:
        return {"check": name, "passed": True, "detail": f"no route: {exc}"}
    return {"check": name, "passed": False, "detail": f"connected to {DIRECT_ADDRESS}"}


async def check_model_api(model: str) -> dict[str, Any]:
    from claude_agent_sdk import ClaudeAgentOptions, ResultMessage, query

    name = "model_api_via_proxy"
    options = ClaudeAgentOptions(
        model=model,
        tools=[],
        max_turns=1,
        max_budget_usd=0.05,
        setting_sources=[],
        system_prompt="Reply with exactly one word.",
    )
    result: ResultMessage | None = None
    try:
        async for message in query(prompt="Say ok.", options=options):
            if isinstance(message, ResultMessage):
                result = message
    except Exception as exc:  # noqa: BLE001 - report any SDK failure as a failed check
        return {"check": name, "passed": False, "detail": f"{type(exc).__name__}: {exc}"}

    if result is None:
        return {"check": name, "passed": False, "detail": "no result message"}
    return {
        "check": name,
        "passed": not result.is_error,
        "detail": (result.result or "").strip()[:200],
        "errors": result.errors,
        "cost_usd": result.total_cost_usd,
        "duration_ms": result.duration_ms,
    }


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python -m gauntlet.sandbox.smoke <model>", file=sys.stderr)
        return 2
    results = [
        check_proxy_blocks_other_hosts(),
        check_no_direct_route(),
        asyncio.run(check_model_api(sys.argv[1])),
    ]
    for result in results:
        print(json.dumps(result))
    return 0 if all(r["passed"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
