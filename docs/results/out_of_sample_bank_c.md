# Out-of-sample check: phrase bank C

Bank C is an LLM paraphrase of the held-out bank B (`scripts/make_bank_c.py`), so its wording does not come from
our word lists. 400 calls, seed 2024, offline mock judge (`callguard generate --n 400 --seed 2024 --bank C`).

| Stage | Macro precision | Macro recall | Notes |
|---|---|---|---|
| First run, untouched code | 0.957 | 0.723 | P13 0.00, P17 0.34, P15 0.15 recall |
| After adding general vocabulary to the P13 and P17 lexicons and P17 safe frames | 0.967 | 0.787 | P13 0.80, P17 precision 0.92 / recall 0.90 |

The second row was tuned on bank C, so it is no longer a clean out-of-sample number. What the first run found were
real lexicon gaps ("asli vyakti" for a human; "please provide your UPI PIN" not seen as a request), fixed with general
vocabulary in YAML, not copied phrases. Remaining weak spots with the mock judge: P15 (injection compliance), P20, P12.
They need the real judge or a better mock heuristic.

A real-judge run on bank C and a second, untouched paraphrase (bank D) could not be completed: the Gemini project
reached its monthly spending cap (HTTP 429, RESOURCE_EXHAUSTED).
