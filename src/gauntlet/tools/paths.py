"""Path allowlists per role. Resolves symlinks and '..' before checking."""

from dataclasses import dataclass
from pathlib import Path, PurePosixPath

# Never readable or writable by any agent.
PROTECTED_NAMES = frozenset({".git", ".hidden_tests", ".vuln_check", ".gauntlet"})


class PathDenied(PermissionError):
    """A tool tried to touch a path outside its role's allowlist."""


def _is_secret(name: str) -> bool:
    return name == ".env" or name.startswith(".env.")


@dataclass(frozen=True)
class PathPolicy:
    """What one role may read and write inside the repo.

    Paths are given relative to the repo root with forward slashes. writable holds
    folder or file prefixes; the empty string means the whole repo. read_only holds
    prefixes that stay unwritable even inside a writable prefix.
    """

    root: Path
    writable: tuple[str, ...] = ()
    read_only: tuple[str, ...] = ()

    def _resolve(self, relative: str) -> tuple[Path, PurePosixPath]:
        if not relative or "\x00" in relative:
            raise PathDenied("empty or invalid path")
        candidate = PurePosixPath(relative.replace("\\", "/"))
        if candidate.is_absolute() or (candidate.parts and ":" in candidate.parts[0]):
            raise PathDenied(f"{relative}: use a path relative to the repo root")

        root = self.root.resolve()
        full = (root / candidate).resolve()  # follows symlinks and collapses '..'
        try:
            inside = PurePosixPath(full.relative_to(root).as_posix())
        except ValueError:
            raise PathDenied(f"{relative}: outside the repo") from None

        for part in inside.parts:
            if part in PROTECTED_NAMES or _is_secret(part):
                raise PathDenied(f"{relative}: protected path")
        return full, inside

    def check_read(self, relative: str) -> Path:
        full, _ = self._resolve(relative)
        return full

    def check_write(self, relative: str) -> Path:
        full, inside = self._resolve(relative)
        if inside == PurePosixPath("."):
            raise PathDenied(f"{relative}: not a file path")
        if not any(_under(inside, prefix) for prefix in self.writable):
            raise PathDenied(f"{relative}: this role may not write here")
        if any(_under(inside, prefix) for prefix in self.read_only):
            raise PathDenied(f"{relative}: read-only for this role")
        return full

    def is_visible(self, full: Path) -> bool:
        """Whether a path found while listing may be shown to the agent."""
        try:
            inside = full.resolve().relative_to(self.root.resolve())
        except ValueError:
            return False
        return not any(p in PROTECTED_NAMES or _is_secret(p) for p in inside.parts)


def _under(path: PurePosixPath, prefix: str) -> bool:
    if prefix == "":
        return True
    prefix_path = PurePosixPath(prefix)
    return path == prefix_path or prefix_path in path.parents
