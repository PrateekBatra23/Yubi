"""Measure real judge requests and provider-reported tokens for an audit of the development sample.

Usage: uv run python scripts/measure_judge_cost.py [--input data/sample/calls.jsonl] [--limit 400]
         [--price-in P --price-out P]
Uses .env (JUDGE_*), turns the response cache off so every request is really sent, writes to a scratch
directory and never reads data/heldout. The key is never printed. Prices are per million tokens and
are whatever the user passes: there are no defaults.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import tempfile
from pathlib import Path
from typing import Any

from callguard.app import build_pipeline
from callguard.config import JudgeSettings
from callguard.ingest.loader import load_records
from callguard.policy.loader import load_policy_pack


def find_usage(obj: Any) -> Any:
    """Walk the wrapper chain (``_inner``) down to the backend that counts provider usage."""
    while obj is not None and not hasattr(obj, "prompt_tokens"):
        obj = getattr(obj, "_inner", None)
    return obj


def main() -> int:
    """Run one audit with the real judge and print measured usage."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--input", default="data/sample/calls.jsonl")
    ap.add_argument("--policies", default="policies/rbi_recovery_v1.yaml")
    ap.add_argument("--limit", type=int, default=0, help="audit only the first N calls (0 = all)")
    ap.add_argument("--price-in", type=float, default=None)
    ap.add_argument("--price-out", type=float, default=None)
    a = ap.parse_args()
    if "heldout" in a.input:
        print("Refusing: data/heldout is for the final evaluation only.")
        return 2
    js = JudgeSettings().model_copy(update={"cache": "off"})
    pack = load_policy_pack(a.policies)
    records = load_records(a.input, format="auto", strict=False, pack=pack).records
    if a.limit:
        records = records[: a.limit]
    with tempfile.TemporaryDirectory() as tmp:
        pipe, store = build_pipeline(pack, tmp, js)
        summary = asyncio.run(pipe.run(records))
        store.close()
    u = find_usage(pipe.judge)
    if u is None:
        print("The configured judge does not report usage (mock backend?).")
        return 2
    n = len(records)
    res = {"model": u.model, "calls": n, "http_requests": u.http_requests, "prompt_tokens": u.prompt_tokens,
           "completion_tokens": u.completion_tokens, "judge_errors": getattr(summary, "judge_errors", None)}
    scale = 100_000 / n
    res["per_100k_calls"] = {"requests": round(u.http_requests * scale), "prompt_tokens": round(u.prompt_tokens * scale),
                              "completion_tokens": round(u.completion_tokens * scale)}
    if a.price_in is not None and a.price_out is not None:
        res["cost_usd_this_run"] = round(u.prompt_tokens / 1e6 * a.price_in + u.completion_tokens / 1e6 * a.price_out, 4)
        res["cost_usd_per_100k_calls"] = round(res["cost_usd_this_run"] * scale, 2)
    print(json.dumps(res, indent=2))
    Path("docs/results").mkdir(parents=True, exist_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
