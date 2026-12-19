# Traces

JSONL, one event per line. Every file can be read top to bottom to follow one run.

| folder | what | produced by |
|---|---|---|
| `eval/graph_before_fix/graph/` | LangGraph workflow **before** the relevance gate (the documented failure) | `python -m eval.run_eval --pipelines graph --no-gate --label graph_before_fix` |
| `eval/offline_after_fix/{loop,mcp,graph}/` | all three pipelines after the fix, one file per question (q01-q13) | `python -m eval.run_eval --backend offline --embedder hashing --label offline_after_fix` |
| `vision/vision_offline_ocr/` | the visual next-action path on 9 images (v01-v09) | `python -m eval.run_vision_eval --backend offline --label vision_offline_ocr` |
| `eval/app/offline_rules/` | the app's agent loop on `eval/app_cases.json` (one file per case and run) | `python -m eval.run_app_eval --label offline_rules` |
| `legacy_pipeline/` | real qwen3.5:4b runs of the original fixed pipeline (demo data) | the app, December 2026 |

Event types: `run_start`, `decision` (the policy's chosen tool, arguments and one-line thought), `observation`
(tool result), `validation_error`, `duplicate_call`, `answer_rejected` (grounding check), `node` (one LangGraph node),
`proposal` / `vision_start` / `vision_end` (visual path), `run_end` (final status and answer, plus `usage_total`:
model provider, calls, input/output tokens, model time, cost in USD and wall time - 0 tokens for offline runs).

The committed agent traces were produced with the offline backend (deterministic policy, hashing embedder, Tesseract
OCR) because the build machine had no access to the model weights; re-running the two commands above on a machine
with Ollama and Qwen writes model traces next to them (labels default to the model name).
