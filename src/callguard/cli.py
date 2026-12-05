"""CallGuard command line interface."""

import json

import typer

app = typer.Typer(help="CallGuard: audit loan-collection voice agent calls.", no_args_is_help=True)


@app.callback()
def main(
    ctx: typer.Context,
    judge_backend: str = typer.Option(None, "--judge-backend", help="Judge backend name."),
    judge_concurrency: int = typer.Option(None, "--judge-concurrency", help="Max concurrent judge requests."),
    log_level: str = typer.Option("INFO", "--log-level", help="Log level."),
) -> None:
    """CallGuard global options."""
    import logging

    logging.basicConfig(level=log_level.upper())
    ctx.obj = {"judge_backend": judge_backend, "judge_concurrency": judge_concurrency}


def _judge_settings(ctx: typer.Context):  # type: ignore[no-untyped-def]
    """JUDGE_* settings with global CLI flags taking precedence over the environment."""
    from callguard.config import get_judge_settings

    js = get_judge_settings()
    obj = ctx.obj or {}
    upd = {k: v for k, v in (("backend", obj.get("judge_backend")), ("concurrency", obj.get("judge_concurrency"))) if v}
    return js.model_copy(update=upd)


def _load_pack(path: str):  # type: ignore[no-untyped-def]
    """Load a policy pack or exit with code 2 and a clear message."""
    from callguard.policy.loader import PolicyError, load_policy_pack

    try:
        return load_policy_pack(path)
    except PolicyError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc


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
def validate(
    input: str = typer.Option(..., "--input", help="File or directory of call records."),
    format: str = typer.Option("auto", "--format", help="auto, callguard, messages or text."),
    strict: bool = typer.Option(False, "--strict", help="Reject unknown keys and naive datetimes."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory for ingest_report.json."),
) -> None:
    """Run ingestion only and print the ingest report."""
    import json

    from callguard.ingest.loader import load_records, write_report
    from callguard.policy.loader import load_policy_pack

    pack = load_policy_pack(policies)
    res = load_records(input, format=format, strict=strict, pack=pack)
    write_report(res, out)
    typer.echo(json.dumps(res.report, indent=2, ensure_ascii=False))
    if res.dead_letters:
        typer.echo(f"{len(res.dead_letters)} record(s) dead-lettered; see {out}/dead_letter.jsonl")


@app.command()
def audit(
    ctx: typer.Context,
    input: str = typer.Option(..., "--input", help="File or directory of call records (any supported format)."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory."),
    format: str = typer.Option("auto", "--format", help="auto, callguard, messages or text."),
    strict: bool = typer.Option(False, "--strict", help="Reject unknown keys and naive datetimes."),
    judge: bool = typer.Option(True, "--judge/--no-judge", help="Run Layer 3."),
) -> None:
    """Audit a file or directory and write verdicts, the review queue, alerts and the ingest report."""
    import asyncio

    from callguard.app import build_pipeline, self_check
    from callguard.ingest.loader import load_records, write_report
    from callguard.sinks import write_outputs

    pack = _load_pack(policies)
    res = load_records(input, format=format, strict=strict, pack=pack)
    try:
        pipe, store = build_pipeline(pack, out, _judge_settings(ctx), judge_enabled=judge)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    summary = asyncio.run(pipe.run(res.records))
    summary.input_records, summary.dead_lettered = res.input_lines, len(res.dead_letters)
    verdicts = pipe.sink.all_verdicts()
    write_outputs(out, verdicts, res.dead_letters)
    write_report(res, out)
    store.conn.commit()
    typer.echo(summary.model_dump_json(indent=2))
    problems = self_check({r.call_id for r in res.records}, verdicts)
    if problems:
        typer.echo("self-check failed:\n  " + "\n  ".join(problems), err=True)
        raise typer.Exit(3)


@app.command()
def replay(
    ctx: typer.Context,
    input: str = typer.Option(..., "--input", help="File of call records."),
    rate: float = typer.Option(50.0, "--rate", help="Calls per second."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory."),
    limit: int = typer.Option(0, "--limit", help="Replay only the first N records (0 = all)."),
) -> None:
    """Feed a file as a live stream and report arrival-to-verdict latency (out/latency.json)."""
    import asyncio

    from callguard.app import build_pipeline
    from callguard.ingest.loader import load_records
    from callguard.replay import replay as run_replay
    from callguard.replay import write_latency
    from callguard.sinks import write_outputs

    pack = _load_pack(policies)
    res = load_records(input, pack=pack)
    records = res.records[:limit] if limit else res.records
    pipe, store = build_pipeline(pack, out, _judge_settings(ctx), streaming=True)
    summary, report = asyncio.run(run_replay(pipe, records, rate))
    write_latency(report, out)
    write_outputs(out, pipe.sink.all_verdicts(), res.dead_letters)
    store.conn.commit()
    typer.echo(json.dumps({**report, "summary": summary.model_dump()}, indent=2))


@app.command()
def bench(
    n: int = typer.Option(2000, "--n", help="Number of synthetic calls."),
    seed: int = typer.Option(11, "--seed", help="Generator seed."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory."),
) -> None:
    """Benchmark Layers 1-2 throughput on generated calls (out/bench.json)."""
    from callguard.bench import environment, layers12_throughput, write_bench
    from callguard.synth.generator import generate

    pack = _load_pack(policies)
    records, _ = generate(n, seed, "A")
    report = {"environment": environment(pack, "mock", seed), "layers_1_2": layers12_throughput(pack, records)}
    write_bench(report, out)
    typer.echo(json.dumps(report, indent=2))


@app.command()
def schema(out: str = typer.Option("schema/callrecord.schema.json", "--out", help="Output path.")) -> None:
    """Write the CallRecord JSON schema."""
    from callguard.schema_gen import write_schema

    write_schema(out)
    typer.echo(f"wrote {out}")


if __name__ == "__main__":
    app()
