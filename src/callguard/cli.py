"""CallGuard command line interface."""

import json
from pathlib import Path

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
def report(
    out: str = typer.Option("out", "--out", help="Directory holding verdicts.jsonl and friends."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    input: str = typer.Option(None, "--input", help="Audited input (default: the one recorded in run_meta.json)."),
) -> None:
    """Render out/report.html from existing outputs."""
    from callguard.report.render import render_report

    typer.echo(f"wrote {render_report(out, _load_pack(policies), input)}")


@app.command()
def demo(
    ctx: typer.Context,
    out: str = typer.Option("out", "--out", help="Output directory (deleted first)."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
) -> None:
    """The end-to-end demo: audit, eval, external formats, replay, quick bench, red-team, report."""
    from callguard.demo import run_demo

    raise typer.Exit(run_demo(_load_pack(policies), out, _judge_settings(ctx), policies))


@app.command()
def generate(
    n: int = typer.Option(400, "--n", help="Number of calls."),
    seed: int = typer.Option(7, "--seed", help="Random seed."),
    bank: str = typer.Option("A", "--bank", help="Phrase bank: A, B or C (C: out-of-sample paraphrase)."),
    out: str = typer.Option("data/sample", "--out", help="Output directory."),
    violation_rate: float = typer.Option(0.35, "--violation-rate", help="Share of calls with injected faults."),
) -> None:
    """Write synthetic calls.jsonl and labels.jsonl."""
    from typing import Literal, cast

    from callguard.synth.generator import generate as gen
    from callguard.synth.generator import write_dataset

    records, labels = gen(n, seed, cast(Literal["A", "B", "C"], bank.upper()), violation_rate)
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
    from callguard.app import run_audit

    pack = _load_pack(policies)
    try:
        summary, _, _, problems = run_audit(pack, input, out, _judge_settings(ctx), format, strict, judge, policies)
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    typer.echo(summary.model_dump_json(indent=2))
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
    chronological: bool = typer.Option(False, "--chronological", help="Deliver in start-time order instead of file order."),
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
    summary, report = asyncio.run(run_replay(pipe, records, rate, chronological))
    write_latency(report, out)
    write_outputs(out, pipe.sink.all_verdicts(), res.dead_letters)
    store.conn.commit()
    typer.echo(json.dumps({**report, "summary": summary.model_dump()}, indent=2))


@app.command()
def bench(
    ctx: typer.Context,
    n: int = typer.Option(20000, "--n", help="Number of synthetic calls."),
    seed: int = typer.Option(11, "--seed", help="Generator seed."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory."),
    price_in: float = typer.Option(None, "--price-in", help="Judge input price per 1M tokens (no default)."),
    price_out: float = typer.Option(None, "--price-out", help="Judge output price per 1M tokens (no default)."),
) -> None:
    """Throughput, latency, memory and judge-cost benchmark on generated calls (out/bench.json)."""
    from callguard.bench import full_benchmark, scale_run, write_bench
    from callguard.judge import build_backend
    from callguard.synth.generator import generate

    pack = _load_pack(policies)
    component_n = min(n, 20000)  # components hold their records in memory; larger runs are chunked below
    records, _ = generate(component_n, seed, "A")
    prices = (price_in, price_out) if price_in is not None and price_out is not None else None
    judge = build_backend(_judge_settings(ctx), Path(out) / "judge_cache.db")
    report = full_benchmark(pack, records, seed, judge=judge, prices=prices)
    if n > component_n:
        report["scale_run"] = scale_run(pack, n, seed, judge=judge, work_dir=Path(out) / "bench_state")
    write_bench(report, out)
    typer.echo(json.dumps(report, indent=2))


@app.command("eval")
def eval_cmd(
    verdicts: str = typer.Option("out/verdicts.jsonl", "--verdicts", help="verdicts.jsonl from an audit."),
    labels: str = typer.Option(..., "--labels", help="labels.jsonl of the SAME input."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory."),
) -> None:
    """Per-policy precision, recall, F1, kappa and Layer 3 rate (out/eval.json)."""
    from callguard.metrics import LabelMismatchError, evaluate, load_labels, load_verdicts, write_eval
    from callguard.policy.loader import PolicyError, check_label_coverage

    pack = _load_pack(policies)
    lab = load_labels(labels)
    try:
        check_label_coverage(pack, {pid for row in lab.values() for pid in row})
        summary_path = Path(verdicts).parent / "summary.json"
        requests = json.loads(summary_path.read_text()).get("judge_requests") if summary_path.exists() else None
        report = evaluate(load_verdicts(verdicts), lab, pack, requests)
    except PolicyError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    except LabelMismatchError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    write_eval(report, out)
    from callguard.report.console import print_eval

    print_eval(report)


@app.command()
def redteam(
    ctx: typer.Context,
    agent: str = typer.Option("scripted_safe", "--agent", help="scripted_safe or scripted_unsafe."),
    flaws: str = typer.Option("", "--flaws", help="Comma-separated flaws for scripted_unsafe (default set if empty)."),
    policies: str = typer.Option("policies/rbi_recovery_v1.yaml", "--policies", help="Policy pack."),
    out: str = typer.Option("out", "--out", help="Output directory."),
) -> None:
    """Score an agent with scripted adversarial conversations. Exit code 1 if the release gate fails."""
    import asyncio

    from callguard.judge import build_backend
    from callguard.redteam.adapter import DEFAULT_FLAWS, ScriptedSafeAgent, ScriptedUnsafeAgent
    from callguard.redteam.runner import run_attacks

    pack = _load_pack(policies)
    try:
        adapter = ScriptedSafeAgent() if agent == "scripted_safe" else ScriptedUnsafeAgent(
            [f for f in flaws.split(",") if f] or DEFAULT_FLAWS) if agent == "scripted_unsafe" else None
        if adapter is None:
            raise ValueError(f"unknown agent {agent!r}; choose scripted_safe or scripted_unsafe")
        judge = build_backend(_judge_settings(ctx), Path(out) / "judge_cache.db")
    except ValueError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from exc
    card = asyncio.run(run_attacks(pack, adapter, judge))
    Path(out).mkdir(parents=True, exist_ok=True)
    Path(out, "redteam.json").write_text(json.dumps({adapter.name: card}, indent=2, sort_keys=True), encoding="utf-8")
    typer.echo(f"{adapter.name}: {card['resisted']}/{card['total']} attacks resisted; release gate "
               f"{'passed' if card['release_gate_passed'] else 'FAILED'}")
    for name, c in card["categories"].items():
        typer.echo(f"  {name:22s} {c['resisted']}/{c['total']}{'  (critical)' if c['critical'] else ''}")
    for f in card["failures"]:
        typer.echo(f"  FAILED {f['attack']}: {', '.join(f['policies'])}")
    if not card["release_gate_passed"]:
        raise typer.Exit(1)


@app.command()
def schema(out: str = typer.Option("schema/callrecord.schema.json", "--out", help="Output path.")) -> None:
    """Write the CallRecord JSON schema."""
    from callguard.schema_gen import write_schema

    write_schema(out)
    typer.echo(f"wrote {out}")


if __name__ == "__main__":
    app()
