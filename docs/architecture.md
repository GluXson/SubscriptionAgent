# Architecture and trust boundaries

![Architecture and trust boundaries](architecture.svg)

Source: `docs/architecture.dot` (`dot -Tsvg docs/architecture.dot -o docs/architecture.svg`). The same structure as a
Mermaid sketch (renders on GitHub):

```mermaid
flowchart LR
  subgraph U[Untrusted input - data, never instructions]
    Q[User text] ; F[Images / PDFs] ; H[Browser history] ; T[Terms of service]
  end
  subgraph APP[App process - Python decides]
    UI[NiceGUI chat] --> P[Fixed pipeline] --> R[Tool registry + hooks] --> TS[21 tools]
    UI --> L[Bounded agent loop] --> TB[Read-only agent tools]
    UI --> V[Visual path: NextAction]
    G[LangGraph workflow] --> TB
    TB --> FE[FastEmbed index]
  end
  subgraph MCP[Local MCP server - stdio, read-only]
    M[5 tools]
  end
  subgraph LLM[Model runtime - proposes, never acts]
    O[Ollama + Qwen 3.5]
  end
  Q --> UI ; F --> UI ; H --> P ; T --> FE
  L -. --tools mcp .-> M --> TB
  L -- Decision JSON --> O ; G -- classify/answer JSON --> O ; V -- NextAction JSON --> O ; TS -- narrow tasks --> O
```

## Components

| component | file | role |
|---|---|---|
| Fixed pipeline | `main.py` | history -> files -> manual -> summary -> goal -> sliders -> two variants (unchanged order) |
| Tool registry | `core/registry.py`, `tools/hooks/` | every tool call: input/output validation, cache, redaction, trace, progress |
| Bounded agent loop | `agent/loop.py`, `agent/policy.py` | the model picks the next tool; results decide the next step; max 6 steps |
| Agent tools | `agent/toolbox.py` | `list_subscriptions`, `get_subscription`, `cost_summary` (reuses the `report` tool), `find_overlaps`, `search_terms` |
| MCP server | `mcp_server/server.py`, `agent/mcp_client.py` | the same tools over stdio for any MCP client |
| LangGraph workflow | `agent/graph.py` | classify -> retrieve -> grade -> generate -> verify, with rewrite and refuse branches |
| Retrieval | `agent/retrieval.py` | FastEmbed `BAAI/bge-small-en-v1.5`; hashing fallback only when the model cannot be loaded |
| Visual path | `agent/vision.py` | the vision model proposes one `NextAction`; Pydantic + business checks; user confirms |
| Traces | `agent/tracing.py` | JSONL per run in `traces/` |

## Trust boundaries

| boundary | what crosses it | control |
|---|---|---|
| User / documents -> app | questions, images, PDFs, history, terms | treated as data; every prompt says so; images can only lead to `add_subscription`, `ask_user` or `ignore`; instruction-like text in images is flagged (`injection_suspected`) |
| App -> model | prompts with data | model runs locally (127.0.0.1); no data leaves the computer |
| Model -> app | proposals (Decision, Classification, Grounded, NextAction) | JSON-schema constrained output, then Pydantic validation; invalid output is fed back, never executed; after the retry budget a deterministic fallback runs |
| Agent -> tools | tool calls | per-tool argument models (`extra="forbid"`), read-only tools only, duplicate-call guard, step budget |
| Agent -> user | answers | accepted only if citations exist and every number appears in an observation (loop) or the quote is in a gated, same-service chunk (graph); otherwise refuse |
| App <-> MCP server | JSON-RPC over stdio | separate process, no network port, read-only tools annotated `readOnlyHint`, arguments validated by the SDK and again by the agent |
| Visual path -> state | adding a subscription | never automatic: `requires_confirmation=true`; amount must be in the evidence and in OCR text when available |
| Logs -> repository | traces | `redact()` removes emails, long numbers and URL parameters; app logs (`logs/`) and ad-hoc CLI traces (`traces/cli`) are git-ignored; only fixture-based traces are committed |

Nothing in the system can cancel, pay for or change a subscription: "the agent only recommends".
