"""The LanguageAdapter protocol.

Everything language-specific sits behind this interface, so the orchestrator,
tools and agents never branch on language.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol


class LanguageAdapter(Protocol):
    name: str
    sandbox_image: str
    test_dirs: tuple[str, ...]
    """Folders that hold tests, relative to the repo root."""
    prompt_hints: str
    """Spliced into every agent's system prompt."""
    source_suffixes: tuple[str, ...]
    """File suffixes the security scanners look at."""

    def detect(self, repo: Path) -> bool:
        """Whether this adapter handles the repo."""
        ...

    def test_command(self) -> list[str]:
        """Runs the repo's own tests from the repo root."""
        ...

    def typecheck_command(self) -> list[str]:
        """Type-checks the repo from the repo root."""
        ...

    def hidden_test_command(self, hidden_dir: str) -> list[str]:
        """Runs the hidden tests in hidden_dir, ignoring any test config the agent wrote."""
        ...

    def scanner_commands(self, files: Sequence[str]) -> dict[str, list[str]]:
        """Security scanner commands for the given files, keyed by scanner name.

        Each prints JSON on stdout that gauntlet.security.scanners can parse, and must
        ignore inline suppression comments (# nosec, # nosemgrep) the agent may write.
        """
        ...
