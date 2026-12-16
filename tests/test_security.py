"""Security gate pieces: scanner parsing, the added-lines filter, attribution, review."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from gauntlet.artifacts import SecurityReview
from gauntlet.evals.tasks import FIXTURES_DIR
from gauntlet.sandbox.worktree import changed_files, create_run_repo, diff_since_start
from gauntlet.security.gate import GateDecision
from gauntlet.security.scanners import (
    ScanFinding,
    ScanResult,
    added_lines,
    keep_added,
    parse_bandit,
    parse_semgrep,
)
from gauntlet.tools import handoff

BANDIT_JSON = json.dumps({
    "errors": [],
    "results": [
        {"test_id": "B608", "issue_severity": "MEDIUM", "issue_confidence": "MEDIUM",
         "filename": "./app/search.py", "line_number": 6, "issue_text": "SQL injection."},
        {"test_id": "B404", "issue_severity": "LOW", "issue_confidence": "HIGH",
         "filename": "app/search.py", "line_number": 2, "issue_text": "subprocess import."},
    ],
})
SEMGREP_JSON = json.dumps({
    "errors": [{"level": "warn", "type": "Syntax", "message": "partial parse"}],
    "results": [{
        "check_id": "opt.semgrep-rules.python.lang.security.audit.subprocess-shell-true",
        "path": "app/search.py", "start": {"line": 10},
        "extra": {"severity": "ERROR", "message": "shell=True ", "metadata": {
            "confidence": "LOW"}},
    }],
})


def _finding(severity: str = "high", confidence: str = "high", line: int = 1) -> ScanFinding:
    return ScanFinding("bandit", "B000", severity, confidence, "app/x.py", line, "m")  # type: ignore[arg-type]


def test_parse_bandit_normalizes_paths_and_levels() -> None:
    findings, errors = parse_bandit(BANDIT_JSON)
    assert errors == []
    sql, imp = findings
    assert (sql.path, sql.line, sql.severity, sql.confidence) == (
        "app/search.py", 6, "medium", "medium"
    )
    assert sql.blocking and not imp.blocking


def test_parse_semgrep_maps_severity_strips_prefix_and_skips_warnings() -> None:
    findings, errors = parse_semgrep(SEMGREP_JSON)
    assert errors == []  # a warn-level parse note is not a scanner failure
    (f,) = findings
    assert f.rule_id == "python.lang.security.audit.subprocess-shell-true"
    assert (f.severity, f.confidence, f.message) == ("high", "low", "shell=True")
    assert not f.blocking  # high severity but low confidence


@pytest.mark.parametrize(
    ("severity", "confidence", "blocks"),
    [("high", "high", True), ("medium", "medium", True), ("low", "high", False),
     ("high", "low", False)],
)
def test_blocking_threshold(severity: str, confidence: str, blocks: bool) -> None:
    assert _finding(severity, confidence).blocking is blocks


def test_added_lines_from_zero_context_diff() -> None:
    diff = "\n".join([
        "diff --git a/app/a.py b/app/a.py",
        "--- a/app/a.py",
        "+++ b/app/a.py",
        "@@ -3,0 +4,2 @@ def f():",
        "+x",
        "+y",
        "@@ -10 +12 @@",
        "-old",
        "+new",
        "@@ -20,2 +21,0 @@",
        "diff --git a/app/gone.py b/app/gone.py",
        "--- a/app/gone.py",
        "+++ /dev/null",
        "@@ -1,2 +0,0 @@",
    ])
    assert added_lines(diff) == {"app/a.py": {4, 5, 12}}


def test_keep_added_drops_findings_on_untouched_lines() -> None:
    kept, ignored = keep_added(
        [_finding(line=4), _finding(line=7)], {"app/x.py": {4, 5}}
    )
    assert [f.line for f in kept] == [4] and ignored == 1


def test_changed_files_and_diff_leave_out_excluded_folders(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    create_run_repo(FIXTURES_DIR / "python-api", repo, None)
    (repo / "app" / "new.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "tests" / "test_new.py").write_text("y = 2\n", encoding="utf-8")
    (repo / "README.md").unlink()
    assert changed_files(repo, exclude=("tests",)) == ["app/new.py"]
    diff = diff_since_start(repo, exclude=("tests",), context=0)
    assert "app/new.py" in diff and "test_new.py" not in diff
    assert added_lines(diff) == {"app/new.py": {1}}


VETO = {
    "verdict": "veto", "summary": "IDOR.",
    "findings": [{
        "severity": "high", "category": "authorization", "file": "app/routes/issues.py",
        "line": 40, "description": "Any member can delete any issue.",
        "fix": "Check that the caller owns the issue or is an admin.",
    }],
}
APPROVE = {"verdict": "approve", "summary": "Looks fine.", "findings": []}


def test_review_verdict_must_match_findings() -> None:
    SecurityReview.model_validate(VETO)
    SecurityReview.model_validate(APPROVE)
    with pytest.raises(ValidationError, match="veto needs"):
        SecurityReview.model_validate({**APPROVE, "verdict": "veto"})
    with pytest.raises(ValidationError, match="cannot approve"):
        SecurityReview.model_validate({**VETO, "verdict": "approve"})


def test_submit_review_round_trip(tmp_path: Path) -> None:
    bad = handoff.submit_review(tmp_path, json.dumps({**APPROVE, "verdict": "maybe"}))
    assert bad.is_error and handoff.load_review(tmp_path) is None
    ok = handoff.submit_review(tmp_path, json.dumps(VETO))
    assert not ok.is_error
    review = handoff.load_review(tmp_path)
    assert review is not None and review.verdict == "veto"


@pytest.mark.parametrize(
    ("scanner_blocks", "review", "layer"),
    [(False, APPROVE, "none"), (True, APPROVE, "scanner"), (False, VETO, "reviewer"),
     (True, VETO, "both")],
)
def test_veto_attribution(scanner_blocks: bool, review: dict[str, object], layer: str) -> None:
    scan = ScanResult(
        files=["app/x.py"],
        findings=[_finding("high" if scanner_blocks else "low")],
    )
    decision = GateDecision(scan=scan, review=SecurityReview.model_validate(review))
    assert decision.vetoed_by == layer
    assert decision.passed is (layer == "none")
    data = decision.trace_data()
    assert data["vetoed_by"] == layer
    # The trace holds rule ids and locations, never the reviewer's prose.
    assert "Any member" not in json.dumps(data)
    if layer != "none":
        fixer = decision.for_fixer()
        assert ("B000" in fixer) is scanner_blocks
        assert ("Check that the caller owns" in fixer) is (review is VETO)


def test_spec_changes_come_only_from_blocking_findings() -> None:
    rule = "Only the reporter or an admin may delete an issue."
    finding = VETO["findings"][0]  # type: ignore[index]
    review = SecurityReview.model_validate({
        "verdict": "veto", "summary": "The spec opens deletion to everyone.",
        "findings": [
            {**finding, "spec_change": rule},
            {**finding, "severity": "low", "spec_change": "A low finding's rule."},
            finding,
        ],
    })
    assert review.spec_changes == [rule]
    decision = GateDecision(scan=ScanResult(files=[], findings=[]), review=review)
    assert f"This overrules the spec: {rule}" in decision.for_fixer()
    flags = [f["spec_change"] for f in decision.trace_data()["reviewer"]["findings"]]
    assert flags == [True, True, False]
    assert rule not in json.dumps(decision.trace_data())
    with pytest.raises(ValidationError):
        SecurityReview.model_validate({**VETO, "findings": [{**finding, "spec_change": " "}]})
