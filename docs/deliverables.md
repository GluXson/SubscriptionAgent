# Deliverables index (per meeting)

| meeting | requirement | where | how to check |
|---|---|---|---|
| 1 | Bounded loop: the model chooses the next tool, a tool result changes the next step | `agent/loop.py`, `agent/policy.py`, `agent/schemas.py`, `agent/prompts/agent_loop.md` | `python -m agent ask "Does CloudVault charge a penalty for early cancellation?"` - trace shows search, reformulated search, refusal; `pytest tests/agent -k "budget or invalid or duplicate or invented or changes"` |
| 2 | Local MCP server | `mcp_server/server.py`, `agent/mcp_client.py` | `python -m mcp_server.server` (stdio); `python -m agent ask "Which of my subscriptions overlap?" --tools mcp`; `pytest tests/agent -k mcp` |
| 3 | LangGraph workflow with FastEmbed retrieval | `agent/graph.py`, `agent/retrieval.py`, `agent/prompts/graph_*.md` | `python -m agent ask "How do I cancel CloudVault?" --mode graph`; `pytest tests/agent -k graph` |
| 4 | Visual path: the model proposes a Pydantic-validated next action | `agent/vision.py`, `agent/schemas.py` (`NextAction`), `agent/prompts/vision_next_action.md` | `python -m agent vision tests/eval/data/email_xbox.png`; `python -m eval.run_vision_eval`; `pytest tests/agent/test_vision.py` |
| 1-4 | Traces committed | `traces/` (index in `traces/README.md`); app loop: `traces/eval/app/` | open any `traces/eval/.../q12.jsonl` |
| 1-4 | Fixed evaluation, >= 10 questions, >= 3 unanswerable, results | `eval/questions.jsonl` (13, 4 unanswerable), `eval/fixtures/`, `eval/run_eval.py`, `eval/results/` | `python -m eval.run_eval`; `eval/results/summary.md` |
| 1-4 | One failure before and after a fix | `docs/failure_case.md`; commits `67cf06c` (before) and `60b6fca` (fix); `eval/results/graph_before_fix.json` vs `offline_after_fix.json` | `python -m eval.run_eval --pipelines graph --no-gate --label graph_before_fix` |
| 1-4 (app) | Agent loop in the desktop app: the model picks tools via MCP, asks 1-8 variables, returns 1-3 checked scenarios | `agent/planner.py`, `agent/app_tools.py`, `mcp_server/session_server.py`, `agent/session.py`, `main.py` (`run_agent`) | `uv run main.py` -> Demo; `pytest tests/agent/test_app_agent.py` |
| 1 | Every trace records provider, tokens, cost and time | `agent/tracing.py` (`usage_total` in `run_end`), `llm/client.py` (`usage_log`) | any `traces/eval/app/offline_rules/*.jsonl` |
| 2 | Three tool types: read-only, reversible write, sensitive with real user confirmation | `agent/app_tools.py` (`shortlist`, `draft_cancellation`), `agent/planner.py` (`SENSITIVE`) | `pytest tests/agent/test_app_agent.py -k "shortlist or sensitive"` |
| 3 | Graph can ask the user (ambiguous intent) | `agent/graph.py` (`clarify`) | `python -m agent ask "Is there a penalty for cancelling early?" --mode graph` |
| 3 | RAG before the agent and while classifying history | `agent/session.py`, `core/rag.py`, `tools/scripts/detect_subscriptions.py` | `pytest tests/agent/test_app_agent.py -k index` |
| 4 | Evaluation by category (normal x3, ambiguous worst run, tool failure, prompt injection, unauthorized action), time, tokens, cost | `eval/app_cases.json`, `eval/run_app_eval.py`, `eval/results/app_offline_rules.json` | `python -m eval.run_app_eval [--backend ollama]`; `eval/results/summary.md` |
| 4 | Release recommendation, cost, limitations | `docs/report.md` | - |
| 5 | Architecture and trust-boundary diagram | `docs/architecture.md`, `docs/architecture.svg`, `docs/architecture.dot` | - |
| 5 | Report, at most two pages | `docs/report.md` | - |
| 5 | Per-meeting deliverables index | this file | - |
| all | English, README with name and album number | `README.md`; translation commit `38a2c1d` | - |

Before the course work: the fixed-pipeline app (`main.py`, `tools/`, `llm/`, `ui/`), commits `f29af89`, `9bf84d2`.
