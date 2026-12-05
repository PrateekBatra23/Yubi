# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Name:** [YOUR NAME] · **Institution / roll no.:** [YOUR INSTITUTION], [YOUR ROLL NUMBER]
**Repo:** [REPO URL] · **Frozen commit SHA:** [FINAL COMMIT SHA] (code identical to 8ecf8c3; later commits are docs only)

## 1. Problem definition
Autonomous collection agents place about 100,000 calls a day; manual QA of a few percent misses a threat, a wrong
amount or a 9 p.m. call. CallGuard audits every call against 21 policies, each labelled with its
basis (regulation, interpretation, guidance, business, engineering): RBI recovery-conduct directions, the RBI/TRAI
1600xx caller-ID rules, DPDP principles, the FREE-AI report, lender rules and AI-security practice. RBI's
paragraphs do not mention AI; we apply them by analogy: the lender answers for anything calling on its behalf.

## 2. Solution approach and use case
A compliance officer feeds finished calls in any common transcript format. Each call gets a verdict with quoted
evidence, a 0-100 risk score and a route: auto-pass, sample, human review or alert (threats, false claims, credential
requests, injection, wellbeing). A static HTML report shows the review queue. Before release, a red-team suite scores
an agent with scripted attacks using the same checks; a failed Critical category blocks the release. The key
trade-off is a cascade: exact rules and detectors on every call, the LLM judge on every call only for threats and
false claims (P10, P11) and elsewhere only when a detector fires or a stratified sampler picks the call.

## 3. UI design
One self-contained HTML file (no external assets): summary cards, a policy table with violation
rates and 95% Wilson intervals (precision/recall when labels exist), a review queue sorted by risk whose rows expand
to the redacted transcript with evidence highlighted beside the rationale, agent-version breakdown, red-team
scorecard and benchmarks.

## 4. Architecture and technical approach
Ingest (lenient adapters, dead letters) → PII redaction (checksum-validated Aadhaar/Luhn, nothing unredacted leaves
the process) → Layer 1 deterministic checks with a borrower state store (frequency caps, do-not-call windows) →
Layer 2 detectors (script-aware lexicons so Devanagari matches; number, date and disclosure extraction) → Layer 3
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
requests are never compliant; I14 recorded promises match what the customer agreed. State is read as "calls strictly
before this one", so results are independent of arrival order.

## 6. Benchmarks
Held-out synthetic set (400 calls, different seed and phrasing, mock judge): macro precision 1.000, macro recall
0.950; Critical-policy recall 1.00 except P15 (0.40); weakest policies P15 and P19. Layers 1-2: 218 calls/s on one core
(p50 4.6 ms, p99 6.7 ms); full pipeline with the mock judge audits 100,000 calls end to end in 616 s (162 calls/s,
584,000/hour, peak 3.1 GB); replay arrival-to-verdict p50 9 ms, p99 21 ms. Environment: Windows 11 laptop, AMD64
Family 23, 12 logical cores, 7.4 GB, Python 3.12, commit 8ecf8c3. **The data is synthetic and the default judge is
keyword-based; these numbers do not measure a real LLM judge.** Full tables: `out/eval.json`, `out/bench.json`.

## 7. Trade-offs and scalability
Judging P10/P11 on every call costs 100,000 judge requests per 100,000 calls batched (311,900 per policy, 70,000 if only triggers and samples were judged)
and buys wording the word lists miss; fail-closed UNVERIFIED sends more calls to humans during provider outages;
regex plus checksums miss free-text names. At 10× (1M calls a day, about 25 calls/s in the
window) the judge is the bottleneck: remedy is a small distilled Layer 2.5 classifier, adaptive sampling rates and
caching; Redis for per-borrower counters, Postgres for verdicts, and a Kafka topic partitioned by borrower feeding
stateless workers.

## 8. AI assistance audit log
Built with Claude Code. Flawed outputs found by tests and fixed: a redactor that treated OTP digits as money and split
a grouped card number (Hypothesis I5/I11); a judge-prompt nonce anyone knowing the call ID could forge; latency
percentiles that measured queueing. See `docs/AI_AUDIT_LOG.md`.
