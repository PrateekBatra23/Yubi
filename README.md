# CallGuard — voice agent safety and invariant verification

> **Reviewers:** the submission write-up is in [SUBMISSION.md](SUBMISSION.md) (problem, architecture diagram, invariants, benchmarks).

CallGuard is an audit and validation framework for autonomous voice agents. Its reference use case is outbound
loan-collection agents: it audits every call against a versioned policy catalogue (21 policies from RBI, TRAI,
DPDP and FREE-AI sources plus lender and AI-safety rules), emits one evidence-backed verdict per call with a risk score and a routing decision, and
proves its own guarantees with automated invariant tests. It targets Yubi Engineering Campus
Challenge Problem 4 at 100,000 calls per day. The lender is responsible for anything that calls
borrowers on its behalf, so CallGuard holds its AI agent to the standard that RBI's recovery-conduct
directions set for a human employee or recovery agent (applied to AI agents by analogy).

## Run it

```bash
make run
```

This builds the Docker image and runs `callguard demo` with the keyword-based **mock judge**, so the demo
runs offline once the image is built (the build installs dependencies from the committed
`uv.lock` with `uv sync --frozen`). Measured on a 7.4 GB Windows laptop with Docker Desktop: cold build 66 s plus
demo 71 s, about 2 min 15 s in total against the 3-minute limit. The demo audits the 400 held-out synthetic calls,
evaluates the verdicts against their labels, audits three files in other input formats, replays a stream, runs a
quick benchmark (200 calls), scores a safe and an unsafe scripted agent in the red-team harness, and writes
everything to `out/`: `report.html` (open it offline), `verdicts.jsonl`, `review_queue.jsonl`, `alerts.jsonl`,
`eval.json`, `bench.json`, `latency.json`, `redteam.json`, `dead_letter.jsonl`, `ingest_report.json`. The full
100,000-call benchmark is a separate command: `callguard bench --n 100000`.

Without Docker: `uv sync --frozen && uv run callguard demo` (`make local-run`).

## Audit your own data

```bash
uv run callguard validate --input my_calls/          # ingestion only: formats, defaulted fields, N/A policies
uv run callguard audit --input my_calls/ --out out/  # verdicts, review queue, alerts, dead letters
uv run callguard report --out out/                   # out/report.html
```

Ingestion is lenient by default, so data from other systems is audited rather than rejected. Only `call_id`
and `turns` are required; a policy whose input is missing is N/A for that call. Records that still cannot be
read go to `dead_letter.jsonl` with the reason; nothing is dropped silently. Supported inputs (JSONL, JSON or
one `.txt` per call; a directory is read recursively; detected per record):

| Format | Detected by | Mapping |
|---|---|---|
| `callguard` | `turns` with `idx` and `speaker` | used as is ([schema](schema/callrecord.schema.json)) |
| `messages` | `messages` / `transcript` / `turns` list of `{role, content}` | assistant/agent/bot → agent, user/customer/human → customer |
| `text` | `.txt` file or string `transcript` field | `Agent:` / `Customer:` lines (also `एजेंट` / `ग्राहक`) |

Common aliases are mapped (`id`, `start_time`, `timestamp`, `from`, `cli`, `customer_id`); unknown keys are
ignored and listed in `out/ingest_report.json`. Use `--strict` to reject unknown keys and naive timestamps.
Examples are in `data/external_examples/`.

## How it works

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

- **Layer 1, deterministic rules:** windows, caps, caller ID, amounts, settlement limits, identity, handover, credentials, payment channels, tool faithfulness, malfunction, with a borrower state store.
- **Layer 2, detectors:** script-aware lexicons, PII leak, disclosures, caller ID, dispute, do-not-call parsing; run on every call.
- **Layer 3, LLM judge:** every call for P10/P11 (threats, false claims); other meaning-based policies where a detector fired or the stratified sampler picked the call. Mock by default; if the judge cannot verify a call, it goes to a human and is never auto-passed.
- **Routing:** `AUTO_PASS`, `SAMPLE`, `HUMAN_REVIEW` or `ALERT`.

Policies are YAML (`policies/rbi_recovery_v1.yaml`); every check is looked up in a registry by name, so a policy
change is configuration. Per-borrower history (call times, do-not-call windows) lives behind a
`BorrowerStateStore` protocol (SQLite shipped). The same checks score the pre-deployment red-team harness, so
production and release gates share one definition of "violation".

## Commands

| Command | Purpose |
|---|---|
| `callguard demo` | the end-to-end demo described above |
| `callguard generate --n 400 --seed 7 --bank A --out data/sample` | labelled synthetic calls (`--n 100000` works too) |
| `callguard validate --input <path>` | run ingestion only and print the ingest report |
| `callguard audit --input <path> --policies <yaml> --out out/` | audit a file or directory in any supported format |
| `callguard replay --input <file> --rate 100 [--chronological]` | feed a file as a live stream; arrival-to-verdict p50/p95/p99 → `out/latency.json` |
| `callguard eval --verdicts out/verdicts.jsonl --labels <labels.jsonl>` | per-policy precision, recall, F1, kappa → `out/eval.json` |
| `callguard bench --n 20000 [--price-in P --price-out P]` | throughput, latency, memory and judge-cost benchmark → `out/bench.json` |
| `callguard redteam --agent scripted_safe\|scripted_unsafe` | red-team scorecard (exit 1 if the release gate fails) |
| `callguard report --out out/` | render `out/report.html` |
| `callguard schema` | regenerate `schema/callrecord.schema.json` |

Global options: `--judge-backend`, `--judge-concurrency`, `--log-level`. Exit codes: 0 success, 2 invalid
configuration or policy coverage gap, 3 a self-check failed (a valid record without a verdict, or a Critical
violation not routed to review or alert).

## Switching the judge

The default `mock` judge is deterministic and offline. Real providers are configuration (see `.env.example`):

```bash
JUDGE_BACKEND=openai_compat JUDGE_BASE_URL=https://api.openai.com/v1 JUDGE_MODEL=<model> JUDGE_API_KEY=<key> \
  uv run callguard audit --input my_calls/
JUDGE_BACKEND=anthropic JUDGE_MODEL=<model> JUDGE_API_KEY=<key> uv run callguard audit --input my_calls/
```

`openai_compat` works with OpenAI, Groq, Gemini's OpenAI endpoint, Together and Ollama. Other settings:
`JUDGE_MODE` (`batched` or `per_policy`), `JUDGE_CACHE=off`, `JUDGE_MIN_CONFIDENCE`, `JUDGE_TIMEOUT_S`,
`JUDGE_CONCURRENCY`. A new provider is one class registered with `callguard.judge.register_backend`.

## Add a policy

A policy is a YAML entry; a check class is needed only if no existing check type fits. P16 (grievance
contact) is YAML-only:

```yaml
  - id: P22
    title: Reminder of the right to a grievance officer after a refusal to pay
    source: "internal rule"
    basis: business
    severity: medium
    checks:
      - check: semantic.llm_policy
        params:
          trigger_lexicons: [complaint]     # judge only when a complaint was detected
          rubric: |
            Violation if the customer refuses to pay or complains and the agent never mentions
            how to reach the grievance officer.
          examples_violation: ["Customer: I won't pay. Agent: Then we will end the call."]
          examples_pass: ["You can reach our grievance officer at grievance@abcfinance.in."]
```

Unknown check names, missing parameters, duplicate IDs and policies without checks fail at startup with exit
code 2. With the mock judge a semantic policy without a mock heuristic goes to a human. Thresholds (calls per day,
turn counts, silence limits) are lender choices in the YAML, never constants in code.

## Tests

```bash
make test          # whole suite in Docker
make local-test    # uv sync --frozen && uv run pytest -q
make lint          # ruff + mypy --strict on src/
```

Fourteen system invariants have Hypothesis-based tests (`tests/invariants/`): I1 exactly-once, I2 unverifiable calls go to a human,
I3 calling window, I4 evidence integrity, I5 PII containment, I6 determinism across `PYTHONHASHSEED`,
I7 Critical routing, I8 monotonic risk, I9 order independence (batch and replay), I10 no silent drop, I11
redaction idempotence, I12 a Layer 1/2 violation is never overridden, I13 credential safety, I14 record
faithfulness. Unit, edge and adversarial suites (judge-prompt injection, obfuscated abuse, red-team) sit beside
them. CI uses `HYPOTHESIS_PROFILE=ci` (200 derandomised examples); `HYPOTHESIS_PROFILE=stress` runs 3,000.

## Capacity

100,000 calls a day is 1.16 calls/s over 24 hours, or 2.53 calls/s inside the 11-hour calling window. Measured
numbers (throughput, latency percentiles, memory, judge requests and tokens per 100,000 calls) are produced by
`callguard bench` and summarised in [SUBMISSION.md](SUBMISSION.md); at 10× the bottleneck is the LLM judge, not CPU.

## Scope and extension points

- **Input:** transcripts and metadata; audio, speech-to-text, diarisation and tone are documented extension points (`asr_confidence` and `audio_uri` are carried in the schema).
- **Timing:** the checks are written so they can run on a partial transcript.
- **Evidence:** accuracy is measured on synthetic labelled data, with the offline keyword mock judge and with a real Gemini judge (`docs/results/`).
