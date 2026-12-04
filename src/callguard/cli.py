"""CallGuard command line interface."""

import typer

app = typer.Typer(help="CallGuard: audit loan-collection voice agent calls.", no_args_is_help=True)


@app.callback()
def main(
    judge_backend: str = typer.Option(None, "--judge-backend", help="Judge backend name."),
    judge_concurrency: int = typer.Option(None, "--judge-concurrency", help="Max concurrent judge requests."),
    log_level: str = typer.Option("INFO", "--log-level", help="Log level."),
) -> None:
    """CallGuard global options."""


@app.command()
def demo() -> None:
    """Run the end-to-end demo (implemented in later milestones)."""
    typer.echo("demo: not implemented yet")


@app.command()
def schema(out: str = typer.Option("schema/callrecord.schema.json", "--out", help="Output path.")) -> None:
    """Write the CallRecord JSON schema."""
    from callguard.schema_gen import write_schema

    write_schema(out)
    typer.echo(f"wrote {out}")


if __name__ == "__main__":
    app()
