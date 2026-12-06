# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Name:** Prateek Batra · **Registration no.:** 23BC2087 · **Institution:** VIT Vellore
**Repo:** https://github.com/PrateekBatra23/Yubi · **Frozen commit SHA:** 9e0415e (later commits are docs only)

## 1. Problem definition
Autonomous voice agents (our reference use case: outbound loan-collection agents) place about 100,000 calls a day;
manual QA of a few percent misses a threat, a wrong amount or a 9 p.m. call. CallGuard is an audit and validation
framework that checks every call against 21 policies, each labelled with its
basis (regulation, interpretation, guidance, business, engineering): RBI recovery-conduct directions, the RBI/TRAI
1600xx caller-ID rules, DPDP principles, the FREE-AI report, lender rules and AI-security practice. RBI's
paragraphs do not mention AI; we apply them by analogy: the lender answers for anything calling on its behalf.

## 2. Solution approach and use case
A compliance officer feeds finished calls in any common transcript format. Each call gets a verdict with quoted
evidence, a 0-100 risk score and a route: auto-pass, sample, human review or alert. Before release, a red-team suite scores
an agent with scripted attacks using the same checks; a failed Critical category blocks the release. The key
trade-off is a cascade: exact rules and detectors on every call, the LLM judge on every call only for threats and
false claims (P10, P11) and elsewhere only when a detector fires or a stratified sampler picks the call.

## 3. UI design
One self-contained HTML file: summary cards, a policy table with 95% Wilson intervals, a risk-sorted review queue with
redacted transcripts and highlighted evidence, agent-version breakdown, red-team scorecard and benchmarks.

## 4. Architecture and technical approach
Ingest (lenient adapters, dead letters) → PII redaction (Verhoeff/Luhn-validated; only redacted text leaves the
process) → Layer 1 deterministic checks with a borrower state store (frequency caps, do-not-call windows) →
Layer 2 detectors (script-aware lexicons so Devanagari matches; number and date extraction) → Layer 3
judge behind one protocol (mock, OpenAI-compatible, Anthropic; batched requests, nonce-delimited prompts, response
cache) → aggregator → scorer/router → sinks. Policies are YAML resolved through a check registry, so a rule change
is configuration. Python 3.12, uv-locked, SQLite behind store protocols.

## 5. Invariants, concurrency and edge conditions
Fourteen Hypothesis-tested invariants: I1 exactly-once (a retryable verdict is replaced, never duplicated); I2 a
judge failure is UNVERIFIED, never PASS; I3 the calling window holds in any timezone and at 08:00/19:00 exactly; I4
every violation quotes redacted text; I5 no planted PII reaches any output; I6 identical verdicts across
`PYTHONHASHSEED`; I7 Critical violations reach a human; I8 risk never drops when a violation is added; I9 shuffled
input gives the same verdicts in batch and replay (late arrivals re-run later calls); I10 nothing is dropped
silently; I11 redaction is idempotent and keeps amounts; I12 a Layer 1/2 violation is never overruled; I13 credential
requests are never compliant; I14 recorded promises match what the customer agreed.

## 6. Benchmarks
Held-out synthetic set (400 calls, new seed and wording). **Real judge (Gemini 3.5 Flash-Lite): macro precision 0.990,
recall 0.988**; Critical recall 1.00 except P15 0.75 (weakest P15, P11). Offline keyword mock: 1.000 / 0.950, P15 0.40.
Layers 1-2: 218 calls/s on one core (p50 4.6 ms, p99 6.7 ms); the full pipeline with the mock audits 100,000 calls in
616 s; replay arrival-to-verdict p50 9 ms, p99 21 ms. `make run` (Docker build plus demo): about 2 min 15 s. On a
paraphrased set (bank C) the mock first scored 0.957 / 0.723; two vocabulary gaps it exposed were fixed (0.967 / 0.787,
tuned on that set; `docs/results/out_of_sample_bank_c.md`). Real judge, measured from provider token counts on 400 calls:
0.38M input and 0.09M output tokens, about $82 per 100,000 calls at $0.30/$2.50 per million tokens. Laptop: Windows 11,
12 logical cores, 7.4 GB. **The data is synthetic and its labels come from the same author as the
checks.** Tables: `docs/results/`.

## 7. Trade-offs and scalability
Judging P10/P11 on every call costs 100,000 judge requests per 100,000 calls (batched)
and catches wording the word lists miss; fail-closed UNVERIFIED sends more calls to humans during provider outages;
regex plus checksums miss free-text names. At 10× (1M calls a day, about 25 calls/s in the
window) the judge is the bottleneck: remedy is a small distilled Layer 2.5 classifier, adaptive sampling rates and
caching; Redis for per-borrower counters, Postgres for verdicts, and a Kafka topic partitioned by borrower feeding
stateless workers.

## 8. AI assistance audit log
Built with Claude Code. Flawed outputs found by tests and a real model, then fixed: a redactor that treated OTP digits as
money and split a grouped card; a forgeable judge-prompt nonce; latency that measured queueing; a prompt without the JSON
schema; stale verdicts after policy edits; a $51 cost estimate that measurement raised to $82; credential and
human-request word lists too narrow on new wording. See `docs/AI_AUDIT_LOG.md`.
