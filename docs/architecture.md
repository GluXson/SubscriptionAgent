# Architecture and trust boundaries

![Architecture and trust boundaries](architecture.svg)

Source: `docs/architecture.dot` (`dot -Tsvg docs/architecture.dot -o docs/architecture.svg`). The same structure as a
Mermaid sketch (renders on GitHub):

```mermaid
flowchart LR
  subgraph U[Untrusted input - data, never instructions]
    Q[User text] ; F[Images / PDFs] ; H[Browser history] ; T[Terms of service] ; W[Web pages]
  end
  subgraph APP[App process - Python decides]
    UI[NiceGUI chat + agent panel] --> P[PIPELINE: history > files > manual > summary > 2 goal suggestions]
    P --> R1[RAG 1: catalog index] ; P --> R2[RAG 2: session index]
    UI -- goal --> L[AGENT LOOP agent/planner.py]
    L --> C[Python checks on finish]
    L -. ask_user / confirm_action .-> UI
  end
  subgraph MCP[MCP session server - stdio, no port]
    M[read-only tools + shortlist + draft_cancellation + review_scenarios]
  end
  subgraph LLM[Model runtime - proposes, never acts]
    FM[Fast pipeline model] ; AM[Agent model] ; VM[Vision model]
  end
  Q --> UI ; F --> P ; H --> P ; T --> R2 ; W --> M
  P --> FM ; P --> VM ; L -- Decision JSON --> AM ; L -- validated call --> M ; M --> R2 ; M --> FM
```

The course CLI (`python -m agent`: bounded loop, LangGraph, visual path, `mcp_server/server.py`) runs on the fixed
fictional case in `eval/fixtures/` and is described in the README.

## Components

| component | file | role |
|---|---|---|
| Pipeline | `main.py` (up to the goal), `tools/`, `llm/tasks/` | history -> files -> manual -> summary -> two goal suggestions; the fast pipeline model does narrow tasks, the user approves every list |
| RAG 1 | `core/rag.py`, `tools/scripts/detect_subscriptions.py` | unknown history domains get the most similar catalog services as reference before the model classifies them |
| RAG 2 | `agent/session.py` | after the summary: one index over the subscriptions, their catalog entries and terms of service |
| Agent loop | `agent/planner.py`, `agent/prompts/app_agent.md` | the agent model picks the next tool (max 12 steps); `ask_user` (1-8 variables it defines), `finish` (1-3 scenarios) |
| Session tools | `agent/app_tools.py`, `mcp_server/session_server.py` | read-only: `list_subscriptions`, `group_services`, `compare_value`, `search_terms`, `web_search`, `evaluate_scenario`; reversible write: `shortlist`; sensitive (mock): `draft_cancellation`; `review_scenarios` (called by the loop) |
| Answer checks | `agent/planner.py` (`validate_finish`) + `review_scenarios` | coverage, at least one cancellation, distinct scenarios (Jaccard < 0.75), a why per cancellation, evaluated without violations, grounded numbers; then a review against the goal (rules + fast model), max 2 fix rounds |
| Course CLI | `agent/loop.py`, `agent/graph.py`, `agent/vision.py`, `mcp_server/server.py` | bounded loop, LangGraph with clarify / rewrite / refuse branches, visual NextAction |
| Traces | `agent/tracing.py` | JSONL per run; every run_end has `usage_total` (provider, tokens, model time, cost, wall time) |

## Trust boundaries

| boundary | what crosses it | control |
|---|---|---|
| User / documents -> app | questions, images, PDFs, history, terms | treated as data; every prompt says so; images can only lead to `add_subscription`, `ask_user` or `ignore`; instruction-like text in images is flagged (`injection_suspected`) |
| App -> model | prompts with data | model runs locally (127.0.0.1); no data leaves the computer |
| Model -> app | proposals (Decision, Classification, Grounded, NextAction) | JSON-schema constrained output, then Pydantic validation; invalid output is fed back, never executed; after the retry budget a deterministic fallback runs |
| Agent -> tools | tool calls | per-tool argument models (`extra="forbid"`), step budget; read-only tools, one reversible write (`shortlist`, session folder only) and one sensitive mock action (`draft_cancellation`) |
| Agent -> sensitive action | `draft_cancellation` | the server returns `confirmation_required`; the APP asks the user and writes a one-time token; the model has no argument to claim consent; a declined action is reported as `declined_by_user` |
| Agent -> web | `web_search` | Python allow-list (Wikipedia + the domains of the user's services from the catalog), redirects re-checked, page text is data; can be turned off (`agent.web_search`) |
| Agent -> user | answers | accepted only if citations exist and every number appears in an observation (loop) or the quote is in a gated, same-service chunk (graph); otherwise refuse |
| App <-> MCP server | JSON-RPC over stdio | separate process, no network port, read-only tools annotated `readOnlyHint`, arguments validated by the SDK and again by the agent |
| Visual path -> state | adding a subscription | never automatic: `requires_confirmation=true`; amount must be in the evidence and in OCR text when available |
| Logs -> repository | traces | `redact()` removes emails, long numbers and URL parameters; app logs (`logs/`) and ad-hoc CLI traces (`traces/cli`) are git-ignored; only fixture-based traces are committed |

Nothing in the system can cancel, pay for or change a subscription: "the agent only recommends". The only
sensitive action prepares a reminder in the session folder, after the user's explicit "Allow".
