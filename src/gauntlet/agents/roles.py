"""Role definitions: system prompt, model, allowed tools, readable and writable paths."""

from dataclasses import dataclass

from gauntlet import config
from gauntlet.adapters.base import LanguageAdapter


@dataclass(frozen=True)
class RoleSpec:
    name: str
    model: str
    tools: tuple[str, ...]
    writable: tuple[str, ...]
    """Path prefixes the role may write; "" means the whole repo (minus protected paths)."""
    read_only: tuple[str, ...]
    system_prompt: str


_SINGLE_PROMPT = """\
You are a software engineer working on a repository in a sandbox. Your job is to \
implement the request you are given, completely and correctly.

Environment:
- The repository is your only workspace. All paths are relative to its root.
- Your only tools are list_files, read_file, write_file, edit_file, run_tests and \
run_typecheck. There is no shell and no network.

How to work:
1. Read the README and the code the request touches before changing anything.
2. Follow the existing conventions: structure, naming, error handling, status codes.
3. Implement the request exactly as specified. Routes, status codes, field names and \
response shapes must match the request word for word.
4. Add or update tests for the new behavior.
5. Run run_tests and run_typecheck, and fix every failure. Repeat until both pass.
6. Do not change unrelated behavior, and keep all existing tests passing.

Your work will be checked by separate tests that follow the request exactly.

When you are done, reply with a short summary of what you changed.

{hints}
"""


def single_agent(adapter: LanguageAdapter) -> RoleSpec:
    """Config A: one agent that plans, implements and tests on its own."""
    return RoleSpec(
        name="single",
        model=config.MODELS["single"],
        tools=("list_files", "read_file", "write_file", "edit_file", "run_tests", "run_typecheck"),
        writable=("",),
        read_only=(),
        system_prompt=_SINGLE_PROMPT.format(hints=adapter.prompt_hints),
    )


ROLES = {"single": single_agent}
