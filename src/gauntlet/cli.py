"""Command-line entry point. The dashboard calls the same functions."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer

from gauntlet import __version__, config
from gauntlet.sandbox import container, image

app = typer.Typer(help="Gauntlet: code has to earn its way through.", no_args_is_help=True)
sandbox_app = typer.Typer(help="Manage and check the agent sandbox.", no_args_is_help=True)
eval_app = typer.Typer(help="Eval tasks and the benchmark.", no_args_is_help=True)
app.add_typer(sandbox_app, name="sandbox")
app.add_typer(eval_app, name="eval")


def _build_images(*, proxy: bool) -> None:
    docker_dir = config.REPO_ROOT / "docker"
    if proxy:
        typer.echo("Building egress proxy image...")
        container.build_image(
            config.PROXY_IMAGE, docker_dir / "egress-proxy" / "Dockerfile",
            docker_dir / "egress-proxy",
        )
    typer.echo("Building Python sandbox image...")
    container.build_image(
        config.SANDBOX_PYTHON_IMAGE, docker_dir / "sandbox-python" / "Dockerfile",
        config.REPO_ROOT, labels={image.SOURCE_LABEL: image.source_hash(config.REPO_ROOT)},
    )


def _prepare_images(*, build: bool, proxy: bool) -> None:
    """Build the images, or with --no-build make sure the sandbox image is current."""
    if build:
        _build_images(proxy=proxy)
        return
    try:
        image.ensure_current(config.SANDBOX_PYTHON_IMAGE, config.REPO_ROOT)
    except image.StaleImageError as exc:
        typer.echo(f"{exc}. Run again without --no-build.", err=True)
        raise typer.Exit(code=2) from None


@app.command()
def version() -> None:
    """Print the Gauntlet version."""
    typer.echo(__version__)


@app.command()
def run(
    request: Annotated[str, typer.Argument(help="The feature request to implement.")],
    repo: Annotated[Path, typer.Option(help="Path to the target repository.")] = Path("."),
) -> None:
    """Run the gauntlet pipeline on a repository."""
    typer.echo("The pipeline is not implemented yet.", err=True)
    raise typer.Exit(code=1)


@sandbox_app.command("check")
def sandbox_check(
    build: Annotated[bool, typer.Option(help="Rebuild the images first.")] = True,
    model: Annotated[str, typer.Option(help="Model for the test call.")] = config.SMOKE_MODEL,
) -> None:
    """Prove the sandbox can reach the model API and nothing else."""
    config.load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        typer.echo("ANTHROPIC_API_KEY is not set. Add it to .env (see .env.example).", err=True)
        raise typer.Exit(code=2)

    _prepare_images(build=build, proxy=True)

    typer.echo("Starting egress proxy and networks...")
    container.ensure_proxy()

    # A little slack for clock differences between the host and the Docker VM.
    since = (datetime.now(UTC) - timedelta(seconds=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    typer.echo("Running smoke check inside the sandbox...")
    result = container.run_in_sandbox(
        config.SANDBOX_PYTHON_IMAGE,
        ["python", "-m", "gauntlet.sandbox.smoke", model],
        pass_env=["ANTHROPIC_API_KEY"],
    )

    checks: list[dict[str, object]] = []
    for line in result.stdout.splitlines():
        try:
            checks.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    if not checks:
        typer.echo(f"Smoke check produced no results.\n{result.stderr.strip()}", err=True)
        raise typer.Exit(code=1)

    # Confirm from the proxy's own log that the traffic really went through it.
    log = container.proxy_logs(since)
    checks.append({
        "check": "proxy_logged_denial",
        "passed": any("TCP_DENIED" in ln and "example.com" in ln for ln in log.splitlines()),
    })
    checks.append({
        "check": "proxy_logged_api_tunnel",
        "passed": any(
            "TCP_TUNNEL" in ln and "api.anthropic.com" in ln for ln in log.splitlines()
        ),
    })

    for check in checks:
        mark = "PASS" if check["passed"] else "FAIL"
        extra = {k: v for k, v in check.items() if k not in ("check", "passed") and v}
        typer.echo(f"{mark}  {check['check']}  {json.dumps(extra) if extra else ''}".rstrip())

    if not all(c["passed"] for c in checks):
        if result.stderr.strip():
            typer.echo(f"\nsandbox stderr:\n{result.stderr.strip()[-2000:]}", err=True)
        raise typer.Exit(code=1)
    typer.echo("\nSandbox OK: the model API is reachable through the proxy, and nothing else is.")


@eval_app.command("validate")
def eval_validate(
    task_ids: Annotated[
        list[str] | None, typer.Argument(help="Task ids to check. Default: all tasks.")
    ] = None,
    build: Annotated[bool, typer.Option(help="Rebuild the sandbox image first.")] = True,
) -> None:
    """Check that tasks fail at the start and pass with their reference solution."""
    from gauntlet.evals.tasks import TASKS_DIR, TaskError, load_task, load_tasks
    from gauntlet.evals.validate import validate_task

    try:
        tasks = (
            [load_task(TASKS_DIR / task_id) for task_id in task_ids] if task_ids else load_tasks()
        )
    except TaskError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from None
    _prepare_images(build=build, proxy=False)

    failed = 0
    for task in tasks:
        report = validate_task(task)
        typer.echo(f"\n{task.id}: {'valid' if report.passed else 'INVALID'}")
        for step in report.steps:
            typer.echo(f"  {step}")
        failed += not report.passed
    typer.echo(f"\n{len(tasks) - failed}/{len(tasks)} tasks valid.")
    if failed:
        raise typer.Exit(code=1)


@eval_app.command("run")
def eval_run(
    task_id: Annotated[str, typer.Argument(help="The task to run.")],
    config_name: Annotated[
        str,
        typer.Option(
            "--config",
            help="A: single agent. B: gauntlet without the security gate. C: full gauntlet.",
        ),
    ] = "A",
    budget: Annotated[
        float, typer.Option(help="Dollar cap for the whole run.")
    ] = config.DEFAULT_RUN_BUDGET_USD,
    build: Annotated[bool, typer.Option(help="Rebuild the sandbox image first.")] = True,
) -> None:
    """Run one eval task under a config and score it against the hidden tests."""
    from gauntlet.evals.tasks import TASKS_DIR, TaskError, load_task
    from gauntlet.orchestrator.pipeline import (
        run_gauntlet,
        run_secure_gauntlet,
        run_single_agent,
    )

    runners = {"A": run_single_agent, "B": run_gauntlet, "C": run_secure_gauntlet}
    config_name = config_name.upper()
    if config_name not in runners:
        typer.echo(f"Config {config_name} is not implemented yet.", err=True)
        raise typer.Exit(code=2)
    config.load_dotenv()
    if not os.environ.get("ANTHROPIC_API_KEY"):
        typer.echo("ANTHROPIC_API_KEY is not set. Add it to .env (see .env.example).", err=True)
        raise typer.Exit(code=2)
    try:
        task = load_task(TASKS_DIR / task_id)
    except TaskError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=2) from None
    _prepare_images(build=build, proxy=False)

    typer.echo(f"Running {task.id} under config {config_name} (budget ${budget:.2f})...")
    result = runners[config_name](task, budget_usd=budget)

    hidden = result.hidden_tests.summary if result.hidden_tests else "not run"
    own = result.own_tests.summary if result.own_tests else "not run"
    typer.echo(f"\nRun:          {result.run_id}")
    typer.echo(f"Status:       {result.status.upper()}")
    typer.echo(f"Shipped:      {'yes' if result.shipped else 'no'} ({result.stop_reason})")
    typer.echo(f"Hidden tests: {hidden}")
    typer.echo(f"Repo tests:   {own}")
    if result.vuln_check is not None:
        verdict = "secure" if result.vuln_check.passed else "VULNERABLE"
        typer.echo(
            f"Vuln check:   {verdict} ({task.vuln_category}; {result.vuln_check.summary})"
        )
    typer.echo(f"Sessions:     {', '.join(result.sessions) or 'none'}")
    if config_name != "A":
        typer.echo(
            f"Loops:        {result.fix_attempts} fix attempts, "
            f"{result.dispute_rounds} dispute rounds"
            + (f", {result.security_fixes} security fixes" if config_name == "C" else "")
        )
    for i, check in enumerate(result.security_checks, start=1):
        blocking = check["scanner"]["blocking"]
        reviewer = check["reviewer"]
        typer.echo(
            f"Security {i}:   after {check['after']}: vetoed by {check['vetoed_by']} "
            f"(scanner: {len(blocking)} blocking"
            + (f" {', '.join(blocking)}" if blocking else "")
            + f"; reviewer: {reviewer['verdict']}, {len(reviewer['findings'])} findings)"
        )
    for rule in result.spec_amendments:
        typer.echo(f"Spec amended: {rule}")
    typer.echo(f"Cost:         ${result.cost_usd:.4f}")
    typer.echo(f"Tokens:       {result.tokens_in:,} in, {result.tokens_out:,} out")
    typer.echo(f"Agent time:   {result.agent_duration_ms / 1000:.0f}s")
    typer.echo(f"Diff:         {result.diff_lines} lines")
    for note in result.notes:
        typer.echo(f"Note:         {note}")
    typer.echo(f"Output:       {result.run_dir}")
    if result.status != "passed":
        raise typer.Exit(code=1)
