# Legacy pipeline traces (recorded before the agent work)

Real runs of the original fixed pipeline (`main.py` stages, before the agent loop existed), recorded on the author's
Windows machine with the local model **qwen3.5:4b** through Ollama, in **demo mode** (mock browser history and the
mock bank statement - no personal data):

| file | date | events | LLM calls |
|---|---|---|---|
| `demo_run_2026-12-05.jsonl` | 2026-12-05 | 39 | 13 |
| `demo_run_2026-12-13.jsonl` | 2026-12-13 | 37 | 13 |
| `startup.jsonl` | - | runtime start-up and model prefetch | - |

Each line is one event: `tool` (a tool call through the registry with its validated input and output),
`llm_task` / `llm_call` (one narrow model task, token counts, latency and the raw JSON answer).

These runs predate the translation of the project to English, so the model's text answers inside them are in
Polish. They show the fixed pipeline (every stage always runs in the same order) that Meeting 1 replaced with the
bounded agent loop; the English traces of the agent are in `traces/eval/` and `traces/vision/`.

A third run from the same period read the author's real browser history and is deliberately not committed.
New runs of the app write to `logs/traces/`, which is git-ignored
because they contain personal data.
