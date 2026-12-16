"""Pydantic models for typed handoffs: spec, test dispute, dispute resolution,
security review.

Agents submit these through tools that validate them before writing, and the
orchestrator validates them again on read. A malformed handoff fails loudly
instead of drifting through the pipeline.
"""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class _Artifact(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class InterfaceItem(_Artifact):
    name: str = Field(min_length=1, description="e.g. 'POST /issues/{id}/labels' or 'def f(x)'")
    contract: str = Field(
        min_length=1,
        description="Exact behavior: inputs, outputs, status codes, error shapes, side effects.",
    )


class Criterion(_Artifact):
    id: str = Field(pattern=r"^AC\d+$", description="AC1, AC2, ...")
    text: str = Field(min_length=1, description="One testable statement.")


class Spec(_Artifact):
    """The planner's output: what to build, precise enough to test without the code."""

    summary: str = Field(min_length=1)
    interface: list[InterfaceItem] = Field(min_length=1)
    acceptance_criteria: list[Criterion] = Field(min_length=1)
    files_to_change: list[str] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="after")
    def _unique_criteria(self) -> Self:
        ids = [c.id for c in self.acceptance_criteria]
        if len(ids) != len(set(ids)):
            raise ValueError("acceptance criterion ids must be unique")
        return self


class TestDispute(_Artifact):
    """Filed by the builder or fixer when it believes a test contradicts the spec."""

    __test__ = False  # not a pytest test class

    test_file: str = Field(min_length=1)
    test_name: str = Field(min_length=1)
    criterion_id: str | None = Field(default=None, description="The criterion at issue, if any.")
    spec_quote: str = Field(min_length=1, description="The spec text the test contradicts.")
    reason: str = Field(min_length=1)


class DisputeResolution(_Artifact):
    """The tester's answer to one dispute."""

    test_file: str = Field(min_length=1)
    test_name: str = Field(min_length=1)
    verdict: Literal["upheld", "amended", "removed"]
    reason: str = Field(min_length=1)


ReviewSeverity = Literal["critical", "high", "medium", "low"]
ReviewCategory = Literal[
    "authorization", "authentication", "injection", "secrets_exposure", "input_trust",
    "path_traversal", "data_exposure", "other",
]
BLOCKING_REVIEW_SEVERITIES: frozenset[str] = frozenset({"critical", "high", "medium"})


class ReviewFinding(_Artifact):
    severity: ReviewSeverity
    category: ReviewCategory
    file: str = Field(min_length=1)
    line: int | None = Field(default=None, ge=1)
    description: str = Field(min_length=1, description="What is wrong and how it is exploited.")
    fix: str = Field(min_length=1, description="What the fixer should change.")
    spec_change: str | None = Field(
        default=None,
        min_length=1,
        description=(
            "Only when the spec itself calls for the unsafe behavior: the rule the spec "
            "must state instead, as a testable statement about behavior that does not "
            "mention the code. The tests are rewritten from it. Leave it out when only "
            "the code is wrong."
        ),
    )


class SecurityReview(_Artifact):
    """The security reviewer's verdict on the diff."""

    verdict: Literal["approve", "veto"]
    summary: str = Field(min_length=1)
    findings: list[ReviewFinding] = Field(default_factory=list)

    @property
    def spec_changes(self) -> list[str]:
        """Rules from blocking findings that overrule the spec."""
        return [
            f.spec_change for f in self.findings
            if f.spec_change and f.severity in BLOCKING_REVIEW_SEVERITIES
        ]

    @model_validator(mode="after")
    def _verdict_matches_findings(self) -> Self:
        blocking = [f for f in self.findings if f.severity in BLOCKING_REVIEW_SEVERITIES]
        if self.verdict == "veto" and not blocking:
            raise ValueError("a veto needs at least one finding of medium severity or higher")
        if self.verdict == "approve" and any(
            f.severity in ("critical", "high") for f in self.findings
        ):
            raise ValueError("cannot approve with a critical or high finding; veto instead")
        return self
