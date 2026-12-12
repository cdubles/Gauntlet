"""Command-line entry point. The dashboard calls the same functions."""

from pathlib import Path
from typing import Annotated

import typer

from gauntlet import __version__

app = typer.Typer(help="Gauntlet: code has to earn its way through.", no_args_is_help=True)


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
