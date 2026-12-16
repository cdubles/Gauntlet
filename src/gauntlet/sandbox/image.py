"""Tie a sandbox image to the source it was built from.

The Python sandbox image bakes in Gauntlet's own code (agent roles and prompts, tools)
and the fixture's dependencies. A run with --no-build uses whatever the image holds,
so after an edit it would quietly run the old agents. The build stamps a hash of every
file the image copies in as a label; commands that skip the build check it first.
"""

import hashlib
from collections.abc import Iterable
from pathlib import Path

from gauntlet.sandbox.container import DockerError, docker

SOURCE_LABEL = "gauntlet.source"

# What docker/sandbox-python/Dockerfile copies from the repo, plus the Dockerfile itself.
PYTHON_SANDBOX_SOURCES = (
    "pyproject.toml",
    "README.md",
    "src",
    "fixtures/python-api",
    "docker/sandbox-python",
)

# The same exclusions as .dockerignore, for the folders above.
_SKIP_DIRS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


class StaleImageError(RuntimeError):
    """The image is missing, unlabeled, or built from different source."""


def _files(root: Path, sources: Iterable[str]) -> list[Path]:
    found: list[Path] = []
    for source in sources:
        path = root / source
        if path.is_file():
            found.append(path)
        elif path.is_dir():
            found += [
                p for p in path.rglob("*")
                if p.is_file()
                and not _SKIP_DIRS.intersection(p.relative_to(root).parts)
                and not any(part.endswith(".egg-info") for part in p.relative_to(root).parts)
            ]
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def source_hash(root: Path, sources: Iterable[str] = PYTHON_SANDBOX_SOURCES) -> str:
    """sha256 over the files' paths and contents. Line endings are normalized, so git
    rewriting LF as CRLF on checkout does not make an image look stale."""
    digest = hashlib.sha256()
    for path in _files(root, sources):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
        digest.update(b"\0")
    return digest.hexdigest()


def image_source(tag: str) -> str | None:
    """The source hash an image was built with: None if the image does not exist,
    "" if it was built without the label."""
    result = docker(
        "image", "inspect", "--format", f'{{{{ index .Config.Labels "{SOURCE_LABEL}" }}}}',
        tag, check=False,
    )
    if result.returncode != 0:
        return None
    value = result.stdout.strip()
    return "" if value == "<no value>" else value


def ensure_current(tag: str, root: Path, sources: Iterable[str] = PYTHON_SANDBOX_SOURCES) -> None:
    """Raise StaleImageError unless the image was built from the source as it is now."""
    try:
        built = image_source(tag)
    except DockerError as exc:
        raise StaleImageError(str(exc)) from exc
    if built is None:
        raise StaleImageError(f"image {tag} does not exist; build it first")
    if built == "":
        raise StaleImageError(f"image {tag} predates source labels; rebuild it")
    if built != source_hash(root, sources):
        raise StaleImageError(
            f"image {tag} was built from different source (src/, the fixture, "
            "pyproject.toml, README.md or its Dockerfile changed since); rebuild it"
        )
