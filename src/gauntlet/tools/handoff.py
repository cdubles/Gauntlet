"""submit_spec, file_test_dispute, submit_resolution and submit_review.

Each validates its artifact with Pydantic before writing it to the session's
output folder. Validation errors go back to the agent so it can correct them.
"""

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from gauntlet.artifacts import DisputeResolution, SecurityReview, Spec, TestDispute
from gauntlet.tools.files import ToolResult

SPEC_FILE = "spec.json"
REVIEW_FILE = "review.json"
DISPUTES_DIR = "disputes"
RESOLUTIONS_DIR = "resolutions"


def _errors(exc: ValidationError) -> str:
    lines = [
        f"- {'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()
    ]
    return "invalid artifact:\n" + "\n".join(lines)


def _write_numbered(folder: Path, artifact: BaseModel) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{len(list(folder.glob('*.json'))) + 1:02d}.json"
    path.write_text(artifact.model_dump_json(indent=2), encoding="utf-8")
    return path


def submit_spec(out_dir: Path, spec_json: str) -> ToolResult:
    try:
        spec = Spec.model_validate_json(spec_json)
    except ValidationError as exc:
        return ToolResult(_errors(exc), is_error=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / SPEC_FILE).write_text(spec.model_dump_json(indent=2), encoding="utf-8")
    return ToolResult(
        f"spec accepted: {len(spec.interface)} interface items, "
        f"{len(spec.acceptance_criteria)} acceptance criteria"
    )


def file_test_dispute(out_dir: Path, fields: dict[str, Any]) -> ToolResult:
    try:
        dispute = TestDispute.model_validate(fields)
    except ValidationError as exc:
        return ToolResult(_errors(exc), is_error=True)
    path = _write_numbered(out_dir / DISPUTES_DIR, dispute)
    return ToolResult(
        f"dispute {path.stem} filed. The tester will review it after your session ends; "
        "do not work around the test in the meantime."
    )


def submit_resolution(out_dir: Path, fields: dict[str, Any]) -> ToolResult:
    try:
        resolution = DisputeResolution.model_validate(fields)
    except ValidationError as exc:
        return ToolResult(_errors(exc), is_error=True)
    path = _write_numbered(out_dir / RESOLUTIONS_DIR, resolution)
    return ToolResult(f"resolution {path.stem} recorded ({resolution.verdict})")


def submit_review(out_dir: Path, review_json: str) -> ToolResult:
    try:
        review = SecurityReview.model_validate_json(review_json)
    except ValidationError as exc:
        return ToolResult(_errors(exc), is_error=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / REVIEW_FILE).write_text(review.model_dump_json(indent=2), encoding="utf-8")
    return ToolResult(f"review accepted: {review.verdict}, {len(review.findings)} findings")


def load_spec(out_dir: Path) -> Spec | None:
    path = out_dir / SPEC_FILE
    return Spec.model_validate_json(path.read_text(encoding="utf-8")) if path.is_file() else None


def load_review(out_dir: Path) -> SecurityReview | None:
    path = out_dir / REVIEW_FILE
    if not path.is_file():
        return None
    return SecurityReview.model_validate_json(path.read_text(encoding="utf-8"))


def load_disputes(out_dir: Path) -> list[TestDispute]:
    return [
        TestDispute.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted((out_dir / DISPUTES_DIR).glob("*.json"))
    ]


def load_resolutions(out_dir: Path) -> list[DisputeResolution]:
    return [
        DisputeResolution.model_validate_json(p.read_text(encoding="utf-8"))
        for p in sorted((out_dir / RESOLUTIONS_DIR).glob("*.json"))
    ]


SPEC_SCHEMA_TEXT = json.dumps(Spec.model_json_schema(), indent=1)
REVIEW_SCHEMA_TEXT = json.dumps(SecurityReview.model_json_schema(), indent=1)
