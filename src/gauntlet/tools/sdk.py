"""Expose the wrapped tools to an Agent SDK session, tracing every call.

The tools run in-process with the SDK session, inside the sandbox container.
Each role gets only the tools named in its RoleSpec.
"""

import asyncio
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from claude_agent_sdk import McpSdkServerConfig, SdkMcpTool, create_sdk_mcp_server, tool

from gauntlet.adapters.base import LanguageAdapter
from gauntlet.tools import files, handoff
from gauntlet.tools.commands import run_command
from gauntlet.tools.files import ToolResult
from gauntlet.tools.paths import PathPolicy
from gauntlet.tracing.writer import TraceWriter

SERVER_NAME = "gauntlet"


def full_name(short_name: str) -> str:
    """The name the model sees for one of our tools."""
    return f"mcp__{SERVER_NAME}__{short_name}"


@dataclass(frozen=True)
class ToolContext:
    role: str
    policy: PathPolicy
    adapter: LanguageAdapter
    tracer: TraceWriter
    out_dir: Path
    """Where this session's handoff artifacts are written."""


@dataclass(frozen=True)
class _ToolDef:
    description: str
    schema: dict[str, Any]
    run: Callable[[ToolContext, dict[str, Any]], ToolResult]


def _schema(properties: dict[str, str], required: Sequence[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {k: {"type": "string", "description": v} for k, v in properties.items()},
        "required": list(required),
        "additionalProperties": False,
    }


_TOOLS: dict[str, _ToolDef] = {
    "list_files": _ToolDef(
        "List files under a directory of the repo, recursively. Paths are relative to the "
        "repo root.",
        _schema({"directory": "Directory relative to the repo root. Default: '.'"}, []),
        lambda ctx, a: files.list_files(ctx.policy, a.get("directory") or "."),
    ),
    "read_file": _ToolDef(
        "Read a UTF-8 text file from the repo.",
        _schema({"path": "File path relative to the repo root."}, ["path"]),
        lambda ctx, a: files.read_file(ctx.policy, a["path"]),
    ),
    "write_file": _ToolDef(
        "Create or overwrite a file with the given content. Parent folders are created.",
        _schema(
            {"path": "File path relative to the repo root.", "content": "Full file content."},
            ["path", "content"],
        ),
        lambda ctx, a: files.write_file(ctx.policy, a["path"], a["content"]),
    ),
    "edit_file": _ToolDef(
        "Replace one exact occurrence of old_text with new_text in a file. Fails if "
        "old_text is missing or occurs more than once; include surrounding lines to make "
        "it unique.",
        _schema(
            {
                "path": "File path relative to the repo root.",
                "old_text": "Exact text to replace.",
                "new_text": "Replacement text.",
            },
            ["path", "old_text", "new_text"],
        ),
        lambda ctx, a: files.edit_file(ctx.policy, a["path"], a["old_text"], a["new_text"]),
    ),
    "run_tests": _ToolDef(
        "Run the repo's test suite. Returns pass/fail and the end of the output.",
        _schema({}, []),
        lambda ctx, a: run_command(ctx.adapter.test_command(), ctx.policy.root),
    ),
    "run_typecheck": _ToolDef(
        "Run the type checker on the repo. Returns pass/fail and the end of the output.",
        _schema({}, []),
        lambda ctx, a: run_command(ctx.adapter.typecheck_command(), ctx.policy.root),
    ),
    "submit_spec": _ToolDef(
        "Submit the spec as a JSON string matching this JSON Schema. Call it again to "
        "replace an earlier submission. Schema:\n" + handoff.SPEC_SCHEMA_TEXT,
        _schema({"spec_json": "The spec as a JSON object, serialized to a string."},
                ["spec_json"]),
        lambda ctx, a: handoff.submit_spec(ctx.out_dir, a["spec_json"]),
    ),
    "file_test_dispute": _ToolDef(
        "File a dispute against a test you believe contradicts the spec, instead of "
        "working around it. The tester reviews disputes after your session ends.",
        _schema(
            {
                "test_file": "Path of the test file.",
                "test_name": "Name of the test function.",
                "criterion_id": "The acceptance criterion at issue (e.g. AC3), or empty.",
                "spec_quote": "The exact spec text the test contradicts.",
                "reason": "Why the test is wrong.",
            },
            ["test_file", "test_name", "spec_quote", "reason"],
        ),
        lambda ctx, a: handoff.file_test_dispute(
            ctx.out_dir, {**a, "criterion_id": a.get("criterion_id") or None}
        ),
    ),
    "submit_review": _ToolDef(
        "Submit your security review as a JSON string matching this JSON Schema. Call it "
        "again to replace an earlier submission. Schema:\n" + handoff.REVIEW_SCHEMA_TEXT,
        _schema({"review_json": "The review as a JSON object, serialized to a string."},
                ["review_json"]),
        lambda ctx, a: handoff.submit_review(ctx.out_dir, a["review_json"]),
    ),
    "submit_resolution": _ToolDef(
        "Record your decision on one dispute: upheld (test unchanged), amended (you "
        "changed the test) or removed (you deleted the test). Call once per dispute.",
        _schema(
            {
                "test_file": "Path of the disputed test file.",
                "test_name": "Name of the disputed test.",
                "verdict": "One of: upheld, amended, removed.",
                "reason": "Why, with reference to the spec.",
            },
            ["test_file", "test_name", "verdict", "reason"],
        ),
        lambda ctx, a: handoff.submit_resolution(ctx.out_dir, a),
    ),
}

TOOL_NAMES = tuple(_TOOLS)


def _summarize(args: dict[str, Any]) -> dict[str, Any]:
    """Arguments safe to put in the trace: paths and sizes, never file contents."""
    summary: dict[str, Any] = {}
    for key, value in args.items():
        if key in ("path", "directory", "test_file", "test_name", "verdict", "criterion_id"):
            summary[key] = value
        elif isinstance(value, str):
            summary[f"{key}_chars"] = len(value)
    return summary


def _make_tool(ctx: ToolContext, name: str, definition: _ToolDef) -> SdkMcpTool[Any]:
    @tool(name, definition.description, definition.schema)
    async def handler(args: dict[str, Any]) -> dict[str, Any]:
        started = time.monotonic()
        try:
            result = await asyncio.to_thread(definition.run, ctx, args)
        except Exception as exc:  # noqa: BLE001 - report to the agent, keep the run going
            result = ToolResult(f"internal tool error: {type(exc).__name__}: {exc}", True)
        data = _summarize(args) | {"ok": not result.is_error}
        if result.is_error:
            data["error"] = result.text[:300]
        elif name in ("run_tests", "run_typecheck"):
            data["passed"] = result.text.startswith("passed")
        ctx.tracer.emit(
            ctx.role, "tool_call", tool_name=name,
            duration_ms=int((time.monotonic() - started) * 1000), data=data,
        )
        return {"content": [{"type": "text", "text": result.text}], "is_error": result.is_error}

    return handler


def build_tool_server(ctx: ToolContext, names: Sequence[str]) -> McpSdkServerConfig:
    unknown = set(names) - set(_TOOLS)
    if unknown:
        raise ValueError(f"unknown tools: {sorted(unknown)}")
    return create_sdk_mcp_server(
        SERVER_NAME, tools=[_make_tool(ctx, n, _TOOLS[n]) for n in names]
    )
