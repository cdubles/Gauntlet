from pathlib import Path

import pytest

from gauntlet.sandbox import image


def _tree(root: Path) -> Path:
    (root / "src" / "pkg").mkdir(parents=True)
    (root / "src" / "pkg" / "roles.py").write_bytes(b"PROMPT = 'old'\n")
    (root / "pyproject.toml").write_bytes(b"[project]\n")
    return root


SOURCES = ("pyproject.toml", "src")


def test_hash_changes_with_the_source(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    before = image.source_hash(root, SOURCES)
    (root / "src" / "pkg" / "roles.py").write_bytes(b"PROMPT = 'new'\n")
    assert image.source_hash(root, SOURCES) != before


def test_hash_ignores_caches_and_line_endings(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    before = image.source_hash(root, SOURCES)
    (root / "src" / "pkg" / "__pycache__").mkdir()
    (root / "src" / "pkg" / "__pycache__" / "roles.cpython-313.pyc").write_bytes(b"\x00")
    (root / "src" / "pkg.egg-info").mkdir()
    (root / "src" / "pkg.egg-info" / "PKG-INFO").write_bytes(b"x")
    (root / "src" / "pkg" / "roles.py").write_bytes(b"PROMPT = 'old'\r\n")
    (root / "unrelated.md").write_bytes(b"not copied into the image")
    assert image.source_hash(root, SOURCES) == before


def test_a_new_file_counts(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    before = image.source_hash(root, SOURCES)
    (root / "src" / "pkg" / "extra.py").write_bytes(b"")
    assert image.source_hash(root, SOURCES) != before


@pytest.mark.parametrize(
    ("label", "match"),
    [(None, "does not exist"), ("", "predates"), ("0" * 64, "different source")],
)
def test_stale_images_are_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, label: str | None, match: str
) -> None:
    root = _tree(tmp_path)
    monkeypatch.setattr(image, "image_source", lambda tag: label)
    with pytest.raises(image.StaleImageError, match=match):
        image.ensure_current("sandbox", root, SOURCES)


def test_current_image_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = _tree(tmp_path)
    current = image.source_hash(root, SOURCES)
    monkeypatch.setattr(image, "image_source", lambda tag: current)
    image.ensure_current("sandbox", root, SOURCES)
