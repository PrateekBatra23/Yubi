"""Console output for evaluation results."""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.table import Table


def _fmt(x: Any) -> str:
    if x is None:
        return "n/a"
    return f"{x:.3f}" if isinstance(x, float) else str(x)


def print_eval(report: dict[str, Any]) -> None:
    """Print the per-policy table (Critical-policy recall is shown first)."""
    c = Console()
    c.print("[bold]Critical-policy recall[/bold]: " + ", ".join(f"{k}={_fmt(v)}" for k, v in report["critical_recall"].items()))
    m = report["macro"]
    c.print(f"Macro precision {_fmt(m['precision'])}  recall {_fmt(m['recall'])}  ({m['policies_scored']} policies)")
    c.print(f"Layer 3 call rate {_fmt(report['layer3']['call_rate'])}; weakest: {', '.join(report['weakest_policies'])}")
    t = Table("policy", "sev", "tp", "fp", "fn", "tn", "unv", "precision", "recall", "f1", "kappa")
    for pid, x in report["policies"].items():
        t.add_row(pid, str(x["severity"]), str(x["tp"]), str(x["fp"]), str(x["fn"]), str(x["tn"]),
                  str(x["unverified_predicted"]), _fmt(x["precision"]), _fmt(x["recall"]), _fmt(x["f1"]), _fmt(x["kappa"]))
    c.print(t)
