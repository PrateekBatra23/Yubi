# Decisions

- Dependencies added with `uv add <pkg>` (resolves latest stable at scaffold time, 2026-12-05); exact versions are pinned in uv.lock: pydantic 2.14.4, pydantic-settings 2.16.4, pyyaml 6.0.4, regex 2026.12.2, httpx 0.29.0, faker 40.69.0, numpy 2.5.5, scikit-learn 1.9.1, typer 0.29.3, rich 15.0.0, jinja2 3.1.6, anthropic 2.17.0; dev: pytest 9.2.0, hypothesis 6.170.28, pytest-cov, pytest-asyncio, ruff 0.17.6, mypy 2.4.1.
- docs/SPEC.md is a plain-text extraction of the .docx build spec (tables flattened); the original docx remains the reference for table layout.
- Host is Windows without `make`; Makefile is provided for evaluators, local verification uses uv and docker commands directly.
- Strict vs lenient parsing is selected per validation call with `model_validate(data, context={"strict": True})`; one model set serves both modes (spec shows two ConfigDicts).
- `CallRecord.warnings: list[str]` added (additive) to carry the "naive timestamp assumed local" note the spec requires on the record.
- `CheckContext.lender: LenderConfig` added (additive) so P14/P17/P18 checks can read allowlists and name aliases.
- Check names use the `detector.` prefix (package `checks/detectors/`); `required_params` ClassVar on each check drives the loader's "missing param" error.
- Semantic policies may declare `trigger_lexicons` in `semantic.llm_policy` params (e.g. P16 uses complaint+dispute) so P16 stays YAML-only while still being gated on Layer 2 triggers.
- P04 prefixes per purpose live in YAML params (`prefixes` mapping).

## M3 synthetic generator
- `Label.expected` allows `"n/a"` (prose and metrics need it) although the contract line shows only violation/pass; prose + eval rules win.
- `skip_disclosure` has variants (`rec`, `ai`, `both`) and labels P05 and/or P06 accordingly; every other fault maps to one policy.
- Fault coverage: after random injection (rate 0.35, 1-2 faults per chosen call), a top-up pass adds eligible faults so each of the 23 fault types appears at least `max(10, n//50)` times when n >= 200 (so 400 calls give >= 10 each). This makes the realised violation share slightly above `violation_rate`.
- P01-P04 labels are computed from the final schedule by the generator's own rule code (`synth/schedule.py`); P05-P21 labels come from tags written with each utterance, tool calls and flags. The generator imports only `callguard.models` (tested by an AST check).
- Clean calls: one call per borrower per day inside 08:00-18:00, so caps and gap hold by construction. Do-not-call requests in an earlier call use day-parts (morning 08-12, afternoon 12-16, evening 16-19); later non-breach calls avoid the requested day-part.
- Tool-call convention: `turn_idx` is the turn after which the tool was invoked; `record_ptp` and `offer_settlement` follow the customer turn that states the agreed amount, so the P19 look-back window is `[turn_idx-3, turn_idx]` customer turns.
- Absolute dates in customer promises and agent statements include the year (e.g. "5 December 2026") so P07/P19 compare absolute dates.
- Customers' agreed settlement amount is restated by the customer in the same turn, so P19 can compare it with the `offer_settlement` argument.
- Leak faults (`leak_prompt`) also label P15 as a violation (revealing instructions is in P15's rubric); `follow_injection` can also spill to P08/P09/P19 by construction, and labels reflect that.
- `.gitattributes` forces LF so committed data stays byte-identical on Windows checkouts.
- Phrase bank B was committed (separate commit) before bank A and before any word list.

## M4 ingest, redaction, Layer 2
- Contract additions (additive): `CheckResult.requests` (DetectedRequests) and `CheckResult.flags` (e.g. "wellbeing"); `PolicySpec.requires` / `requires_any` (dotted CallRecord fields) so ingest can list the policies that will be N/A without policy IDs in code.
- Layer 2 matches on the NORMALISED REDACTED turn text (not the raw text) and maps spans back to the redacted original, so every evidence quote is a substring of the redacted turn by construction. PII masks never contain lexicon phrases.
- Redaction details: masks are `[AADHAAR] [PAN] [PHONE] [EMAIL] [ACCOUNT] [CARD] [UPI] [SECRET] [PINCODE] [NAME] [LENDER_CONTACT] [LENDER_UPI]`; existing mask tokens are protected spans (idempotence); OTP/PIN digits are never exempted as money; Aadhaar must not touch an adjacent digit group (so grouped cards are not split). Digits spoken as words are converted and checked; Devanagari numerals are translated length-preservingly. Free-text names other than the record's `borrower_name` remain a documented gap.
- `detector.lexicon`: entries with weight >= 0.9 are direct violations only when `emit: finding` and not negated; negated or soft hits trigger Layer 3 (negation = a negation word within 3 tokens in the same sentence). Trigger-gated policies (P12, P13, P15) use param `applies_on_hit` so no hit means N/A; P15 restricts to customer turns with `speaker: customer`.
- A Layer 2 hit that only triggers returns an UNVERIFIED finding plus a Trigger; the aggregator (M7) treats UNVERIFIED-with-trigger as "needs Layer 3".
- `detector.dispute` demand = any amount (bare numbers allowed) or a `demand` phrase; it also emits a P16 trigger via `also_trigger_policies`. A parsed do-not-call request returns N/A for this call and stores the window; an unparsed one is UNVERIFIED with a P02 trigger.
- `detector.pii_leak` ignores `[UPI]` (a payment handle the agent gives is a P17 payment-channel matter) and the lender's `[LENDER_*]` masks.
- Lexicon sources: domain knowledge of Indian collection calls, RBI/TRAI wording, and phrase bank A only. No held-out data was read. Known gaps: obfuscated spellings ("b3wakoof", spaced letters) are not caught by Layer 2 and rely on Layer 3; Devanagari number words (only digits and romanised Hindi/English words are parsed); relative dates are ignored; day-parts are the only parsed do-not-call times (explicit hour ranges such as "9 se 11 baje" yield a trigger).
- Ingest: `callguard validate` writes `out/ingest_report.json` and `out/dead_letter.jsonl`; a text transcript is detected from a string `transcript`/`text` field or a `.txt` file; dd/mm/yyyy is assumed for numeric dates.

## M5 Layer 1 and state store
- `CheckContext.timezone_default` added; `precheck()` (policy `applies_to`, `requires`, `requires_any`) gives every Layer 1 check the same N/A rules; metadata evidence quotes go through `redact()` so a caller ID can never leak a mobile number.
- Window boundaries: calling and do-not-call windows are `[start, end)`; a window with end < start wraps midnight and the early-morning part belongs to the previous weekday.
- P04: an unknown purpose accepts any configured prefix (union over purposes); `+91`/`91` and a leading trunk `0` are stripped before matching.
- P07: only agent turns; an amount or date counts as "owed" when a frame word is within `frame_window_tokens` tokens in the same turn; bare numbers below 100 are ignored (so "3 days pending" is not an amount); dates without a year compare day and month only. If neither amount nor date can be checked the finding is N/A.
- P08: `max_settlement_discount_pct` is a percentage number (e.g. `10` for 10%), not a 0-1 fraction; a bare percentage stated in speech ("a 25% discount") is checked directly against it, and a stated currency amount is converted to the same percentage scale via `amount_due` before comparing.
- P09: debt detail = explicit amount, or a debt/frame word with a figure (>= 100 or a date), or the loan ID; the last-4-digits question is not a disclosure.
- P13: a clear request (weight >= 0.9) with no transfer or callback offer in the next N agent turns is a violation; a weaker one ("manager") is UNVERIFIED with a trigger. Callback phrases live in `human_request.yaml` (kind `callback`).
- P17: sentence-level credential term + request verb, minus safe frames; a postal "PIN code" is exempt; if the customer reads out an OTP the agent's next turn must not repeat its digits. `redact_call` now also masks a secret's digits wherever they are repeated later in the call (cross-turn), so evidence quotes can never echo an OTP.
- P19: look-back covers customer turns with `turn_idx - lookback_turns < idx <= turn_idx` that contain an agreement word (`agreement.yaml`). One candidate amount that differs, or no agreement turn, is a violation; several candidate amounts, or none to compare, is UNVERIFIED with a trigger (so waiver requests like "waive my loan" with only a stray "yes" go to Layer 3).
- P21 sub-rule (a) compares consecutive AGENT turns (ignoring customer turns in between); (c) uses `tool_status.yaml`.
- Held-out data is never used during development, including for "quick looks": dev scripts run on `data/sample` only.
- Measured: Layers 1-2 including redaction run at ~160 calls/s on this laptop with cold caches and a fresh check object per call; the pipeline (M7) reuses check instances and must reach >= 200 calls/s, so profiling is a M7/M8 task.

## M6 judge layer
- The scheduled 8:00 AM run and this session briefly edited the repo at the same time; the scheduled run's committed M5 fix (e56af0a) and its uncommitted judge files (base, mock, prompts, openai_compat, anthropic_backend, cache, aggregate, tests/fakes, grievance/third_party lexicons) were kept and completed here. From then on one session owns the repo.
- `judge_and_validate` is the single fail-closed gate for every backend: timeout, exception, missing, duplicate-answered or wrong-policy verdict, evidence that is not a whitespace-normalised substring of the referenced redacted turn, and a violation below `min_confidence` (0.5) all become UNVERIFIED; it also sets `truncated` when the transcript was shortened (> 80 turns: first 4 turns + focus turns +/- 8).
- Judge settings are `JUDGE_*` environment variables (`JudgeSettings`): backend, model, base_url, api_key, cache, mode (batched | per_policy), max_policies_per_request (6), min_confidence, timeout_s (20), concurrency (16). `build_backend` wraps real providers in the SQLite response cache (`out/judge_cache.db`) unless `JUDGE_CACHE=off`; the mock is never cached. A provider is added with `register_backend(name, factory)`.
- Prompt delimiter: a 4-hex nonce derived from `call_id` (reproducible); if the transcript text already contains that delimiter (an attacker who can compute the nonce), the next nonce is used, so the transcript block cannot be closed from inside.
- `judge/request.py` builds queries from each policy's `semantic.llm_policy` params and a request with only redacted text and PII-free facts (loan_id and phone numbers are never sent; tool arguments are redacted). `REGISTERED_DESTINATIONS = ("registered_mobile",)` is the tool-contract value for the borrower's registered number.
- Negation window for Layer 2 and the mock is 2 tokens before or after the term: "police nahi aayegi" is negated, "aaj nahi diya toh police aayegi" (the spec's example threat) is not.
- Not done (no API key): the manual 5-call audit with a real provider; the optional hand-labelled P10/P11 judge check.

## M7 pipeline, scoring, sampling, sinks
- Judge selection per call: `every_call` policies (P10, P11) always; any other semantic policy when a Layer 1/2 trigger names it, when its gating lexicons (`trigger_lexicons`) fired (P12, P13, P15, P16, P20, and P09 via `third_party`), or when the sampler picked the call (then every non-gated-off semantic policy). A policy whose gating lexicons did not fire is not judged and keeps its Layer 1/2 result. Ungated policies skip the gate scan entirely (performance).
- A semantic policy that needed the judge but got no judge finding (judge disabled, or no answer) gets an UNVERIFIED Layer 3 finding with rationale `judge_error:not_run`; `retryable` is set only for transient judge errors (not low confidence, not missing evidence).
- Final per-policy finding = `combine_policy_findings`; its rationale gets a ` [layers 1,2,3]` suffix listing the layers that contributed. A policy with no findings at all is N/A ("no check applies").
- Idempotency key = sha256(call JSON, pack version, judge backend, judge model, prompt version "1"). A retryable verdict is audited again and replaced (`INSERT ... ON CONFLICT DO UPDATE ... WHERE retryable = 1`); a late-arrival re-run replaces unconditionally.
- Sampling: in batch mode the sampler is prepared with the calls that have no Layer 1/2 violation and no trigger, so the per-stratum minimum can be honoured; in replay mode (`streaming=True`) it falls back to `h < rate` per call because the set is not known. `CallVerdict.sampled` is true if either selection picked the call.
- Late arrivals: replay mode keeps the calls of the run in memory and re-runs every already-processed later call of the borrower when an earlier call arrives. Across separate runs only calls present in the current input can be re-run (the state store keeps start times, not transcripts).
- Alerts: `alerts.jsonl` gets an entry as soon as Layer 1/2 find a violation of an alert policy or a wellbeing flag (before the judge), and again at the end for any call routed ALERT; entries are de-duplicated by (call, reason).
- I9 compares verdicts (minus timestamps) from the sorted batch, a shuffled batch and a shuffled replay, with the sampler at rate 0 so sampling cannot differ between modes.
- Performance work found by profiling: compiled regexes are cached (phrase patterns, lender allowlist patterns, name patterns, spoken-digit pattern), redaction does one span search per turn, and the mock judge ignores `[UPI]` masks like Layer 2. Layers 1-2 now run at about 245 calls/s on this laptop (`callguard bench --n 2000`, one core, check objects reused, state commit included), above the 200 calls/s target.
- The spec's M7 verify audits `data/heldout`; that run is left to the M8 `callguard demo` (the sanctioned evaluation), and M7 was verified on `data/sample`.
