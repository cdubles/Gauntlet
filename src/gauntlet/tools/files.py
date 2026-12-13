"""list_files, read_file, write_file, edit_file."""

from dataclasses import dataclass

from gauntlet.tools.paths import PathDenied, PathPolicy

MAX_READ_BYTES = 200_000
MAX_WRITE_BYTES = 200_000
MAX_LISTED = 500
SKIPPED_DIRS = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", "node_modules", ".venv"})


@dataclass(frozen=True)
class ToolResult:
    text: str
    is_error: bool = False


def _error(message: str) -> ToolResult:
    return ToolResult(message, is_error=True)


def list_files(policy: PathPolicy, directory: str = ".") -> ToolResult:
    try:
        base = policy.check_read(directory)
    except PathDenied as exc:
        return _error(str(exc))
    if not base.is_dir():
        return _error(f"{directory}: not a directory")

    root = policy.root.resolve()
    found: list[str] = []
    for path in sorted(base.rglob("*")):
        if any(part in SKIPPED_DIRS for part in path.relative_to(root).parts):
            continue
        if path.is_file() and policy.is_visible(path):
            found.append(path.relative_to(root).as_posix())
            if len(found) >= MAX_LISTED:
                found.append(f"... (stopped at {MAX_LISTED} files)")
                break
    return ToolResult("\n".join(found) if found else "(no files)")


def read_file(policy: PathPolicy, path: str) -> ToolResult:
    try:
        full = policy.check_read(path)
    except PathDenied as exc:
        return _error(str(exc))
    if not full.is_file():
        return _error(f"{path}: no such file")
    data = full.read_bytes()
    if len(data) > MAX_READ_BYTES:
        return _error(f"{path}: file is larger than {MAX_READ_BYTES} bytes")
    try:
        return ToolResult(data.decode("utf-8"))
    except UnicodeDecodeError:
        return _error(f"{path}: not a UTF-8 text file")


def write_file(policy: PathPolicy, path: str, content: str) -> ToolResult:
    try:
        full = policy.check_write(path)
    except PathDenied as exc:
        return _error(str(exc))
    encoded = content.encode("utf-8")
    if len(encoded) > MAX_WRITE_BYTES:
        return _error(f"{path}: content is larger than {MAX_WRITE_BYTES} bytes")
    if full.is_dir():
        return _error(f"{path}: is a directory")
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_bytes(encoded)
    return ToolResult(f"wrote {path} ({len(encoded)} bytes)")


def edit_file(policy: PathPolicy, path: str, old_text: str, new_text: str) -> ToolResult:
    """Replace old_text with new_text. old_text must occur exactly once."""
    try:
        full = policy.check_write(path)
    except PathDenied as exc:
        return _error(str(exc))
    if not full.is_file():
        return _error(f"{path}: no such file")
    if not old_text:
        return _error("old_text must not be empty")
    current = full.read_text(encoding="utf-8")
    count = current.count(old_text)
    if count != 1:
        return _error(f"{path}: old_text occurs {count} times; it must occur exactly once")
    updated = current.replace(old_text, new_text)
    if len(updated.encode("utf-8")) > MAX_WRITE_BYTES:
        return _error(f"{path}: result is larger than {MAX_WRITE_BYTES} bytes")
    full.write_text(updated, encoding="utf-8", newline="")
    return ToolResult(f"edited {path}")
