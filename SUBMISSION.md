# Problem 4 – AI Voice Agent Safety & Invariant Verification

**Name:** Prateek Batra · **Registration no.:** 23BC2087 · **Institution:** VIT Vellore
**Repo:** https://github.com/PrateekBatra23/Yubi · **Frozen commit SHA:** 9e0415e (later commits are docs only)

## 1. Problem definition
- **Who:** autonomous voice agents (reference use case: outbound loan-collection agents) placing about 100,000 calls a day.
- **Why:** manual QA of a few percent of calls misses a threat, a wrong amount or a 9 p.m. call.
- **What:** CallGuard is an audit and validation framework that checks every call against **21 policies**, each labelled with its basis (regulation, interpretation, guidance, business, engineering).
- **Sources:** RBI recovery-conduct directions, RBI/TRAI 1600xx caller-ID rules, DPDP principles, the FREE-AI report, lender rules and AI-security practice.
- **Principle:** RBI directions are applied to AI agents by analogy: the lender answers for anything calling on its behalf.

## 2. Solution approach and use case
- **User:** a compliance officer feeds finished calls in any common transcript format.
- **Output per call:** a verdict with quoted evidence, a 0-100 risk score and a route: `AUTO_PASS`, `SAMPLE`, `HUMAN_REVIEW` or `ALERT`.
- **Release gate:** a red-team suite scores an agent with scripted attacks using the same checks; a failed Critical category blocks the release.
- **Key trade-off, a cascade:**
  - exact rules and detectors run on every call;
  - the LLM judge runs on every call for threats and false claims (P10, P11);
  - for other policies it runs when a detector fires or a stratified sampler picks the call.

## 3. UI design
One self-contained HTML report (works offline):
- summary cards and a policy table with violation rates and 95% Wilson intervals;
- a risk-sorted review queue whose rows expand to the redacted transcript with highlighted evidence;
- agent-version breakdown, red-team scorecard and benchmarks.

## 4. Architecture and technical approach

```mermaid
flowchart TD
    IN["Call transcripts + metadata<br/>JSONL · JSON · text"] --> ING["Ingest<br/>lenient adapters · dead letters"]
    ING --> RED["PII redaction<br/>Verhoeff / Luhn validated<br/>only redacted text moves on"]
    RED --> L1
    RED --> L2

    subgraph CASCADE["Three-layer cascade"]
        direction TB
        L1["Layer 1: deterministic rules<br/>calling window · frequency caps · caller ID<br/>amounts · identity · credentials"]
        L2["Layer 2: detectors<br/>script-aware lexicons · disclosures<br/>PII leak · dispute · do-not-call"]
        L3["Layer 3: LLM judge<br/>mock · OpenAI-compatible · Anthropic<br/>batched · injection-resistant prompts"]
        L2 -- "detector fired or sampled" --> L3
    end

    ST[("Borrower state store<br/>SQLite")] <--> L1
    L1 --> AGG
    L2 --> AGG
    L3 -- "cannot verify = send to a human, never auto-pass" --> AGG
    AGG["Aggregator<br/>a Layer 1/2 violation is never overruled"] --> SCORE["Risk score 0-100 + routing"]
    SCORE --> OUT["verdicts · review queue · alerts · HTML report"]
    RT["Red-team harness<br/>scripted attacks, release gate"] -. "same checks" .-> CASCADE
```

- **Policies are YAML** resolved through a check registry, so a rule change is configuration.
- **Stack:** Python 3.12, `uv.lock` with `--frozen`, Pydantic v2, SQLite behind store protocols, Docker.
- **Layer 2:** script-aware lexicons (Devanagari matches), number and date extraction.
- **Layer 3:** one judge protocol, nonce-delimited prompts, response cache.

## 5. Invariants, concurrency and edge conditions
Fourteen Hypothesis-tested invariants:

| # | Guarantee | # | Guarantee |
|---|---|---|---|
| I1 | exactly-once (a retryable verdict is replaced, never duplicated) | I8 | risk never drops when a violation is added |
| I2 | a call the judge cannot verify goes to a human, never auto-passed | I9 | shuffled input gives the same verdicts, batch and replay |
| I3 | calling window holds in any timezone, at 08:00/19:00 exactly | I10 | nothing is dropped silently |
| I4 | every violation quotes redacted text | I11 | redaction is idempotent and keeps amounts |
| I5 | no planted PII reaches any output | I12 | a Layer 1/2 violation is never overruled |
| I6 | identical verdicts across `PYTHONHASHSEED` | I13 | credential requests are never compliant |
| I7 | Critical violations reach a human | I14 | recorded promises match what the customer agreed |

## 6. Benchmarks
Held-out synthetic set: 400 calls, new seed and wording.

| Measure | Result |
|---|---|
| Real judge (Gemini 3.5 Flash-Lite) | macro precision **0.990**, recall **0.988** |
| Offline keyword mock judge | precision 1.000, recall 0.950 |
| Layers 1-2 | 218 calls/s on one core (p50 4.6 ms, p99 6.7 ms) |
| Full pipeline, mock judge | 100,000 calls in 616 s |
| Replay, arrival to verdict | p50 9 ms, p99 21 ms |
| `make run` (Docker build + demo) | about **2 min 15 s** |
| Real judge cost, measured from provider token counts (400 calls) | 0.38M input + 0.09M output tokens, about **$82 per 100,000 calls** at $0.30/$2.50 per million tokens |
| Generalisation set (bank C, paraphrased wording) | led to two vocabulary extensions; mock judge after them: precision 0.967, recall 0.787 (`docs/results/out_of_sample_bank_c.md`) |

Laptop: Windows 11, 12 logical cores, 7.4 GB. All figures are measured on synthetic labelled data. Tables: `docs/results/`.

## 7. Trade-offs and scalability
- **Judge on every call for P10/P11:** 100,000 requests per 100,000 calls (batched); it catches wording beyond the word lists.
- **Anything the judge cannot verify goes to a human:** this holds during provider outages too, so no call is auto-passed unchecked.
- **Regex plus checksums:** cover structured identifiers; a Layer 2.5 classifier extends to free-text names.
- **At 10× (1M calls a day, about 25 calls/s in the window)** the judge is the bottleneck. Remedies:
  - a small distilled Layer 2.5 classifier, adaptive sampling rates and caching;
  - Redis for per-borrower counters and Postgres for verdicts;
  - a Kafka topic partitioned by borrower feeding stateless workers.

## 8. AI assistance audit log
Built with Claude Code. Tests and a real-model run caught and fixed these AI-generated issues:
- a redactor that treated OTP digits as money and split a grouped card;
- a forgeable judge-prompt nonce;
- latency that measured queueing;
- a prompt without the JSON schema;
- stale verdicts after policy edits;
- a token-cost estimate, replaced by measured counts;
- word lists, extended after a paraphrased test set.
