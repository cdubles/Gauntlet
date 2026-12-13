"""Runs one Claude Agent SDK session for a role inside the run's sandbox."""

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from claude_agent_sdk import (
    ClaudeAgentOptions,
    HookContext,
    HookMatcher,
    ResultMessage,
    query,
)

from gauntlet.adapters.base import LanguageAdapter
from gauntlet.agents.roles import RoleSpec
from gauntlet.tools.paths import PathPolicy
from gauntlet.tools.sdk import SERVER_NAME, ToolContext, build_tool_server, full_name
from gauntlet.tracing.writer import TraceWriter


@dataclass
class SessionResult:
    ok: bool
    stop_reason: str | None
    num_turns: int
    cost_usd: float
    tokens_in: int
    tokens_out: int
    duration_ms: int
    summary: str
    errors: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _tokens(usage: dict[str, Any] | None) -> tuple[int, int]:
    if not usage:
        return 0, 0
    tokens_in = sum(
        int(usage.get(k) or 0)
        for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
    )
    return tokens_in, int(usage.get("output_tokens") or 0)


async def run_session(
    role: RoleSpec,
    prompt: str,
    *,
    repo: Path,
    out_dir: Path,
    adapter: LanguageAdapter,
    tracer: TraceWriter,
    budget_usd: float,
    max_turns: int,
) -> SessionResult:
    policy = PathPolicy(root=repo, writable=role.writable, read_only=role.read_only)
    ctx = ToolContext(
        role=role.name, policy=policy, adapter=adapter, tracer=tracer, out_dir=out_dir
    )
    allowed = {full_name(n) for n in role.tools}

    async def gate_tools(
        hook_input: Any, tool_use_id: str | None, context: HookContext
    ) -> Any:
        """Second layer behind the tool list: deny and record anything else."""
        tool_name = hook_input.get("tool_name", "")
        if tool_name in allowed:
            return {
                "hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow"}
            }
        tracer.emit(role.name, "tool_denied", tool_name=tool_name)
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": f"{tool_name} is not available to this role",
            }
        }

    options = ClaudeAgentOptions(
        model=role.model,
        system_prompt=role.system_prompt,
        tools=[],  # no built-in tools at all: no Bash, Read, Write, WebFetch, Task
        mcp_servers={SERVER_NAME: build_tool_server(ctx, role.tools)},
        allowed_tools=sorted(allowed),
        hooks={"PreToolUse": [HookMatcher(matcher=None, hooks=[gate_tools])]},
        setting_sources=[],  # ignore any settings or CLAUDE.md files in the repo
        cwd=str(repo),
        max_turns=max_turns,
        max_budget_usd=budget_usd,
    )

    tracer.emit(role.name, "start", data={"model": role.model, "budget_usd": budget_usd})
    result: ResultMessage | None = None
    errors: list[str] = []
    try:
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, ResultMessage):
                result = message
    except Exception as exc:  # noqa: BLE001 - a crashed session is a failed run, not a crash
        errors.append(f"{type(exc).__name__}: {exc}")

    if result is None:
        session = SessionResult(
            ok=False, stop_reason="no_result", num_turns=0, cost_usd=0.0, tokens_in=0,
            tokens_out=0, duration_ms=0, summary="", errors=errors or ["no result message"],
        )
    else:
        tokens_in, tokens_out = _tokens(result.usage)
        session = SessionResult(
            ok=not result.is_error,
            stop_reason=result.subtype,
            num_turns=result.num_turns,
            cost_usd=result.total_cost_usd or 0.0,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            duration_ms=result.duration_ms,
            summary=(result.result or "")[:4000],
            errors=errors + list(result.errors or []),
        )

    tracer.emit(
        role.name, "end",
        cost_usd=session.cost_usd, tokens_in=session.tokens_in, tokens_out=session.tokens_out,
        duration_ms=session.duration_ms,
        data={"ok": session.ok, "stop_reason": session.stop_reason, "turns": session.num_turns},
    )
    return session
