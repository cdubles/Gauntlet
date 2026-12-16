"""User prompts for each session: what this agent needs to know, and nothing more.

The tester never receives anything derived from the implementation: no diff, no
builder summary, no test output from the main repo. Disputes reach it as the
builder's claim about the spec, which is all it needs to judge them. Security
amendments reach it as the reviewer's rule for the spec, never the finding that
points at the code.
"""

from collections.abc import Sequence

from gauntlet.artifacts import DisputeResolution, Spec, TestDispute


def _spec_block(spec: Spec, amendments: Sequence[str] = ()) -> str:
    block = "The spec (JSON):\n```json\n" + spec.model_dump_json(indent=2) + "\n```"
    if amendments:
        listed = "\n".join(f"- {a}" for a in amendments)
        block += (
            "\n\nSecurity amendments. The security review found that the spec calls for "
            "unsafe behavior. These rules override the spec wherever they conflict:\n"
            + listed
        )
    return block


def _request_block(request: str) -> str:
    return "The original request:\n<request>\n" + request.strip() + "\n</request>"


def planner(request: str) -> str:
    return f"{_request_block(request)}\n\nRead the code, then write and submit the spec."


def tester(request: str, spec: Spec) -> str:
    return (
        f"{_request_block(request)}\n\n{_spec_block(spec)}\n\n"
        "Write the tests for this spec. The implementation does not exist yet."
    )


def tester_amendments(request: str, spec: Spec, amendments: Sequence[str]) -> str:
    return (
        f"{_request_block(request)}\n\n{_spec_block(spec, amendments)}\n\n"
        "Your tests were written from the spec before these amendments. Change or "
        "remove every test that requires behavior an amendment forbids, and add tests "
        "for what the amendments require. Keep all other tests as they are."
    )


def tester_disputes(
    request: str, spec: Spec, disputes: list[TestDispute], amendments: Sequence[str] = ()
) -> str:
    listed = "\n\n".join(
        f"Dispute {i}:\n```json\n{d.model_dump_json(indent=2)}\n```"
        for i, d in enumerate(disputes, start=1)
    )
    return (
        f"{_request_block(request)}\n\n{_spec_block(spec, amendments)}\n\n"
        "The builder disputes these tests, claiming they contradict the spec. Judge each "
        "one against the spec and its amendments alone, change or remove the test only "
        f"if it is wrong, and call submit_resolution once for each.\n\n{listed}"
    )


def builder(request: str, spec: Spec) -> str:
    return (
        f"{_request_block(request)}\n\n{_spec_block(spec)}\n\n"
        "The tests for this spec are already in the repo. Implement the spec so they pass."
    )


def fixer(
    request: str,
    spec: Spec,
    *,
    failure_output: str,
    previous_summary: str,
    resolutions: list[DisputeResolution],
    amendments: Sequence[str] = (),
) -> str:
    parts = [_request_block(request), _spec_block(spec, amendments)]
    if previous_summary:
        parts.append(
            "What the previous agent said it did:\n<summary>\n"
            + previous_summary.strip() + "\n</summary>"
        )
    if resolutions:
        listed = "\n".join(
            f"- {r.test_file}::{r.test_name}: {r.verdict}. {r.reason}" for r in resolutions
        )
        parts.append(f"The tester ruled on disputed tests:\n{listed}")
    parts.append(
        "The test gate failed. The end of the test output:\n```\n"
        + failure_output.strip() + "\n```\n\nFind the cause and fix it."
    )
    return "\n\n".join(parts)


REVIEW_DIFF_MAX_CHARS = 60_000


def reviewer(request: str, spec: Spec, diff: str, amendments: Sequence[str] = ()) -> str:
    if len(diff) > REVIEW_DIFF_MAX_CHARS:
        diff = (
            diff[:REVIEW_DIFF_MAX_CHARS]
            + "\n... (diff truncated; read the changed files for the rest)"
        )
    return (
        f"{_request_block(request)}\n\n{_spec_block(spec, amendments)}\n\n"
        "The change to review (test folders left out; you may read them):\n```diff\n"
        + diff.strip() + "\n```\n\nReview it for security problems and submit your verdict."
    )


def fixer_security(
    request: str, spec: Spec, *, findings: str, previous_summary: str,
    amendments: Sequence[str] = (),
) -> str:
    parts = [_request_block(request), _spec_block(spec, amendments)]
    if previous_summary:
        parts.append(
            "What the previous agent said it did:\n<summary>\n"
            + previous_summary.strip() + "\n</summary>"
        )
    parts.append(
        "The tests pass, but the security gate vetoed the change. Fix every finding "
        "below, keeping the spec's behavior (as amended) and all tests passing:\n"
        + findings.strip()
    )
    return "\n\n".join(parts)
