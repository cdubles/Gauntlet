"""Command-line entry point. The dashboard calls the same functions."""

import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated

import typer

from gauntlet import __version__, config
from gauntlet.sandbox import container

app = typer.Typer(help="Gauntlet: code has to earn its way through.", no_args_is_help=True)
sandbox_app = typer.Typer(help="Manage and check the agent sandbox.", no_args_is_help=True)
app.add_typer(sandbox_app, name="sandbox")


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

    docker_dir = config.REPO_ROOT / "docker"
    if build:
        typer.echo("Building egress proxy image...")
        container.build_image(
            config.PROXY_IMAGE, docker_dir / "egress-proxy" / "Dockerfile",
            docker_dir / "egress-proxy",
        )
        typer.echo("Building Python sandbox image...")
        container.build_image(
            config.SANDBOX_PYTHON_IMAGE, docker_dir / "sandbox-python" / "Dockerfile",
            config.REPO_ROOT,
        )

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
