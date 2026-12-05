# Evaluation results (synthetic data)

Produced by `callguard eval` on commit-time code; the judge differs per file.

| File | Set | Judge |
|---|---|---|
| `mock_judge_heldout_eval.json` | held-out (400 calls, seed 1337, phrase bank B) | offline keyword mock |
| `real_judge_heldout_eval.json` | held-out | Gemini `gemini-3.5-flash-lite` via the OpenAI-compatible endpoint (paid tier) |
| `real_judge_sample_eval.json` | development sample (400 calls, seed 7, bank A) | same Gemini model, after the prompt-format, rate-limit and P16-rubric fixes |

The held-out set was judged by the real model exactly once, after all fixes; nothing was tuned on it. The data is
synthetic, labels come from the generator, and the generator and checks share an author.
