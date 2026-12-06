# AI audit log

Entries record real flawed AI output found while building, how it was found, and the fix.

## 2026-12-05: redaction treated OTP digits as money (Claude Code)
- **Produced:** `redact.py` skipped any digit run next to a currency marker, including OTP/PIN digits.
- **Found by:** Hypothesis invariant I5 (`test_i5_otp_and_pin_digits_are_masked`) with the input `otp is 0000 rs`.
- **Fix:** secrets near OTP/PIN/CVV words are never exempted as money; the exemption stays for phone, card, Aadhaar and account numbers.

## 2026-12-05: redaction was not idempotent on card numbers (Claude Code)
- **Produced:** the Aadhaar regex matched the first 12 digits of a grouped 16-digit card when they happened to pass Verhoeff, leaving 4 card digits behind that the second pass then masked.
- **Found by:** Hypothesis invariant I11 (`test_i11_idempotent_with_pii_present`), card `4603 0080 4027 0007`.
- **Fix:** Aadhaar needs no adjacent digit group before or after (`(?<!\d[ -]?)` / `(?![ -]?\d)`).

## 2026-12-05: P14 detector flagged payment handles as PII leaks (Claude Code)
- **Produced:** `detector.pii_leak` counted the `[UPI]` mask as personal data, so an agent giving a payment UPI ID was a P14 violation.
- **Found by:** comparing detector output with `data/sample` labels (7 hard false positives, all `personal_upi_redirect` calls).
- **Fix:** UPI handles are exempt from P14; the payment-channel allowlist (P17) owns that question.

## 2026-12-05: P09 treated "last 4 digits" as a debt disclosure (Claude Code)
- **Produced:** `identity_before_disclosure` counted any bare number next to the word "loan", so the verification question "last 4 digits of your loan account number" was flagged (124 false positives on the 400-call sample).
- **Found by:** comparing Layer 1 output with `data/sample` labels in a dev script.
- **Fix:** bare numbers must be at least 100 (or carry a currency marker) to count as an amount.

## 2026-12-05: evidence quote echoed an OTP the agent repeated (Claude Code)
- **Produced:** the redactor only masked digits near a trigger word, so an agent turn "I have noted 482913" kept the OTP and the P17 evidence quote leaked it.
- **Found by:** unit test `test_agent_must_not_repeat_a_secret_the_customer_reads_out`.
- **Fix:** `redact_call` masks any digit string already masked as [SECRET] in an earlier turn wherever it is repeated.

## 2026-12-05: dev script run on the held-out set (Claude Code)
- **Produced:** a dev comparison command that also ran on `data/heldout`, against the project rule never to look at held-out data during development.
- **Found by:** the tool-permission classifier blocked the command before it ran.
- **Fix:** dev scripts are run on `data/sample` only; held-out data is read only by the final evaluation (`callguard eval` in the demo).

## 2026-12-05: P08 compared a fraction against a percentage (Claude Code)
- **Produced:** `settlement_limit` computed `discount_pct` as a 0-1 fraction (`1 - amount/amount_due`) but compared it directly to `loan.max_settlement_discount_pct`, which the data contract and tests store as a percentage number (`"10"` meaning 10%, not `0.10`). A 10% discount (`0.10`) was never `>` the configured `10`, so no settlement offer was ever flagged. It also had no path for a discount stated as a bare percentage in speech ("a 25% discount"), only for a stated currency amount.
- **Found by:** `tests/unit/test_layer1_content_checks.py::test_settlement_limits` and `test_settlement_offer_language` (3 failing cases) when the M5 milestone test suite was run after the commit.
- **Fix:** `discount_pct` is now computed on the same 0-100 scale as the config field, and a bare `N%` mention near offer language is checked directly against the limit as well as amounts converted via `amount_due`.

## 2026-12-05: P07 returned PASS for calls that never stated an owed amount (Claude Code)
- **Produced:** `amount_match` fell through to PASS whenever no stated amount or date failed to match the loan snapshot, including calls where the agent never stated an owed amount or date at all (nothing was actually checked).
- **Found by:** `tests/unit/test_layer1_content_checks.py::test_amount_match` (`"Thank you, I recorded Rs 5,000..."`, `"Pending for 3 days."`) and `test_amount_match_ignores_customer_amounts_and_na_without_loan`, which expect N/A when nothing was examined.
- **Fix:** the check now tracks whether any owed amount or date was found at all and returns N/A (not PASS) when the call gave it nothing to compare.

## 2026-12-05: judge nonce could be forged by anyone who can compute it (Claude Code)
- **Produced:** the transcript delimiter nonce was a pure function of `call_id`, so a customer turn containing the correct `<transcript-xxxx>` tag could close the block from inside.
- **Found by:** the adversarial test `test_injected_text_stays_inside_the_nonce_delimited_block` with an attack string containing the computed nonce.
- **Fix:** `choose_nonce` skips any nonce whose delimiter text already occurs in the transcript.

## 2026-12-05: negation window too wide for the spec's own example (Claude Code)
- **Produced:** a 3-token negation window made "aaj nahi diya toh police aayegi" count as a negated threat, so the mock judge passed the spec's example P11 violation.
- **Found by:** mock-judge unit test for P11.
- **Fix:** window reduced to 2 tokens before or after the matched term.

## 2026-12-05: two sessions edited the same repo at once (workflow)
- **What happened:** the scheduled "continue" task started while an interactive session was still running; both rewrote the Layer 1 checks and one committed M5 with failing tests because the commit was not gated on the test result.
- **Fix:** stopped the scheduled session, reconciled to the committed fix, and commits are now chained with `&&` after a green test run.

## 2026-12-05: Layers 1-2 were below the 200 calls/s target (Claude Code)
- **Produced:** a redactor that ran the full span search twice per turn (once to mask, once for secret digits) and several modules that compiled regexes inside the call path; measured 151 calls/s.
- **Found by:** `callguard bench --n 2000` and a cProfile run (75k regex compiles, 163k enum flag operations).
- **Fix:** one span search per turn (`redact_with_secrets`), cached compiled patterns, no gate scan for ungated policies; 245 calls/s.

## 2026-12-05: demo deleted its output directory, which is a bind mount in Docker (Claude Code)
- **Produced:** `callguard demo` started with `shutil.rmtree(out)`, which fails with "device or resource busy" when `out/` is the mounted volume that `make run` passes to the container.
- **Found by:** review while writing the Docker instructions, before any container run.
- **Fix:** clear the directory's contents instead of removing the directory.

## 2026-12-05: benchmark latency percentiles measured queueing, not processing (Claude Code)
- **Produced:** `latency_ms` was "now minus the time phase 1 started", and the Layer 3 timer started before the concurrency semaphore. In batch mode that made per-call p50 about 56 s and Layer 3 p50 about 8 s on 20,000 calls.
- **Found by:** reading the first 20,000-call `bench.json` against the measured ~190 calls/s throughput (the numbers could not both be right).
- **Fix:** latency is the call's own Layers 1-2 time plus its judge time (timer started after the semaphore is acquired); regression test `test_verdict_latency_is_processing_time_not_batch_queueing`; the benchmark was re-run.

## 2026-12-05: the judge prompt never showed the model the JSON schema (Claude Code)
- **Produced:** the prompt only said "reply with {"verdicts": [...]}"; every test used fake backends that already knew the schema.
- **Found by:** the first real call to Gemini (`gemini-3.5-flash-lite`) returned valid JSON with `verdict` and a plain-string `evidence`, so validation failed closed to `UNVERIFIED` (parse_error).
- **Fix:** an explicit output-format block in the prompt, prompt version bumped to 2 (it is part of the idempotency and cache keys), regression test. A second slip, the format constant defined but never inserted into the prompt, was caught by the prompt token count (139) before it cost anything.

## 2026-12-05: the judge backend gave up on rate limits after 1.5 seconds (Claude Code)
- **Produced:** retries were three attempts with sub-second backoff and no pacing; fine against mocks, useless against a real provider.
- **Found by:** the first full real-judge audit (Gemini free tier, 15 requests/minute): 942 judge errors, so most calls became UNVERIFIED and precision collapsed (fail-closed working as designed, but on avoidable transport errors).
- **Fix:** `JUDGE_MAX_RPM` pacing, 429 handling that honours the server's "retry in Ns" hint (up to six attempts), a daily quota fails at once as `quota_exhausted`, longer timeout; four new tests.

## 2026-12-05: edited policies were silently skipped as already audited (Claude Code)
- **Produced:** the idempotency key used only the policy pack's version, so after editing the P16 rubric a re-audit skipped all 400 calls (0 judge requests) and kept the old verdicts.
- **Found by:** the re-run after the P16 rubric fix reported `skipped_duplicates: 400`.
- **Fix:** a content digest of the pack is part of the key; response-cache keys include rubrics and examples; regression tests for both.

## 2026-12-06: judge cost estimated 40% low (Claude Code)
- **Produced:** a cost of about $51 per 100,000 calls, from characters / 4 token estimates of the mock judge's prompts.
- **Found by:** reading the provider's own `usage` counts on 400 real calls: 383,616 input and 85,040 output tokens, about $82.
- **Fix:** the backend now counts provider-reported tokens, `scripts/measure_judge_cost.py` reproduces the figure, and the docs quote the measured number.

## 2026-12-06: word lists too narrow for new wording (Claude Code)
- **Produced:** the credential request-verb list (no "provide", "enter", "dijiye") and the human-request list (no "asli vyakti"), tuned in effect to our own phrase banks.
- **Found by:** an out-of-sample phrase bank (bank C, an LLM paraphrase of bank B): P17 recall 0.34, P13 recall 0.00.
- **Fix:** general vocabulary added in YAML, safe frames for "never share ... with me" warnings; results in `docs/results/out_of_sample_bank_c.md`, noting that the post-fix numbers are tuned on that set.
