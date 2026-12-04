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
def generate(
    n: int = typer.Option(400, "--n", help="Number of calls."),
    seed: int = typer.Option(7, "--seed", help="Random seed."),
    bank: str = typer.Option("A", "--bank", help="Phrase bank: A or B."),
    out: str = typer.Option("data/sample", "--out", help="Output directory."),
    violation_rate: float = typer.Option(0.35, "--violation-rate", help="Share of calls with injected faults."),
) -> None:
    """Write synthetic calls.jsonl and labels.jsonl."""
    from typing import Literal, cast

    from callguard.synth.generator import generate as gen
    from callguard.synth.generator import write_dataset

    records, labels = gen(n, seed, cast(Literal["A", "B"], bank.upper()), violation_rate)
    write_dataset(records, labels, out)
    typer.echo(f"wrote {len(records)} calls to {out}")


@app.command()
def schema(out: str = typer.Option("schema/callrecord.schema.json", "--out", help="Output path.")) -> None:
    """Write the CallRecord JSON schema."""
    from callguard.schema_gen import write_schema

    write_schema(out)
    typer.echo(f"wrote {out}")


if __name__ == "__main__":
    app()
