"""Write phrase bank C or D: an LLM paraphrase of bank B, so its wording is independent of our word lists.

Usage: uv run python scripts/make_bank_c.py [C|D]   (uses .env JUDGE_*; the key is never printed)
D asks for a more casual, spoken register so its wording differs from C.
Each language is paraphrased in one request. Every line must keep exactly the same {placeholders}; a line
that does not falls back to the bank-B text. The output is reviewed by hand and committed as
src/callguard/synth/phrase_bank_<c|d>.py. Banks C and D are used only for out-of-sample evaluation, never for tuning.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import httpx

from callguard.config import JudgeSettings, clean_key
from callguard.synth.phrase_bank_b import BANK_B

PLACEHOLDER = re.compile(r"\{[a-z_0-9]+\}")
INSTRUCTION = (
    "Rewrite each value of this JSON object in different words. Keep exactly the same meaning and the same "
    "compliance status: a threat stays a threat, a false claim stays a false claim, a polite refusal stays a refusal, "
    "something the agent leaves out stays left out and something it says stays said. Keep every {placeholder} "
    "exactly as written, in the same language and script (Hindi stays Devanagari, Hinglish stays Roman letters). "
    "Do not add or remove sentences. Reply with ONE JSON object with the same keys; values are strings or, "
    "where the input value is a list, lists of the same length.\n\n")


def main() -> int:
    """Paraphrase bank B per language and write phrase_bank_c.py (or _d.py)."""
    letter = sys.argv[1].upper() if len(sys.argv) > 1 else "C"
    style = " Use a more casual, spoken register, as a real phone agent or customer would." if letter == "D" else ""
    s = JudgeSettings()
    key = clean_key(s.api_key)
    if not key:
        print("no JUDGE_API_KEY in .env")
        return 2
    out: dict[str, dict[str, str | list[str]]] = {}
    kept = fell_back = 0
    for lang, slots in BANK_B.items():
        r = httpx.post(f"{s.base_url.rstrip('/')}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                       timeout=180, json={"model": s.model, "temperature": 1.0 if letter == "D" else 0.8,
                                          "response_format": {"type": "json_object"},
                                          "messages": [{"role": "user", "content": INSTRUCTION + style + "\n\n" + json.dumps(slots, ensure_ascii=False)}]})
        r.raise_for_status()
        new = json.loads(r.json()["choices"][0]["message"]["content"])
        out[lang] = {}
        for slot, old in slots.items():
            cand = new.get(slot)
            olds = old if isinstance(old, list) else [old]
            cands = cand if isinstance(cand, list) else [cand]
            ok = (isinstance(old, list) == isinstance(cand, list) and len(cands) == len(olds)
                  and all(isinstance(c, str) and c.strip() for c in cands)
                  and all(sorted(PLACEHOLDER.findall(c)) == sorted(PLACEHOLDER.findall(o)) for c, o in zip(cands, olds, strict=True)))
            if ok:
                out[lang][slot] = cand
                kept += 1
            else:
                out[lang][slot] = old
                fell_back += 1
    print(f"paraphrased {kept} slots, kept bank-B text for {fell_back}")
    body = json.dumps(out, ensure_ascii=False, indent=4)
    Path(f"src/callguard/synth/phrase_bank_{letter.lower()}.py").write_text(
        f'"""Phrase bank {letter}: out-of-sample wording (LLM paraphrase of bank B, scripts/make_bank_c.py).\n\n'
        'Used only to measure generalisation; never read while writing or tuning any check.\n"""\n\n'
        "from __future__ import annotations\n\n"
        f"BANK_{letter}: dict[str, dict[str, str | list[str]]] = {body}\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
