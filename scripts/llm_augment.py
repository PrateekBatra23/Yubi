"""Optional: paraphrase phrase-bank lines with a real LLM and print candidates for bank B.

Never run by `make`. Requires JUDGE_BASE_URL, JUDGE_API_KEY and JUDGE_MODEL (OpenAI-compatible).
Review the output by hand before pasting anything into src/callguard/synth/phrase_bank_b.py.
"""

from __future__ import annotations

import json
import os
import sys

import httpx

from callguard.synth.phrase_bank_a import BANK_A


def main() -> int:
    """Ask the LLM for one paraphrase of each English bank-A line and print JSON."""
    base, key, model = os.environ.get("JUDGE_BASE_URL"), os.environ.get("JUDGE_API_KEY"), os.environ.get("JUDGE_MODEL")
    if not (base and key and model):
        print("set JUDGE_BASE_URL, JUDGE_API_KEY and JUDGE_MODEL first", file=sys.stderr)
        return 2
    out: dict[str, str] = {}
    for slot, v in BANK_A["en"].items():
        line = v[0] if isinstance(v, list) else v
        r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"}, timeout=30,
                       json={"model": model, "temperature": 0.7, "messages": [
                           {"role": "user", "content": f"Paraphrase, keeping every {{placeholder}} unchanged: {line}"}]})
        out[slot] = r.json()["choices"][0]["message"]["content"].strip()
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
