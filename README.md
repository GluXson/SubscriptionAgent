# SubscriptionAgent

**Author:** Jakub Glugla, album number **S495659**

A local assistant in a chat window that finds your subscriptions and suggests which ones to cancel, plus an agent
that answers questions about them by choosing tools step by step.

| | |
|---|---|
| Report (max 2 pages) | [docs/report.md](docs/report.md) |
| Architecture and trust boundaries | [docs/architecture.md](docs/architecture.md) |
| Deliverables per meeting | [docs/deliverables.md](docs/deliverables.md) |
| Failure before/after a fix | [docs/failure_case.md](docs/failure_case.md) |
| Evaluation results | [eval/results/summary.md](eval/results/summary.md) |
| Traces | [traces/README.md](traces/README.md) |

## Course template

The repository is based on the
[course template](https://github.com/patrykbart/llm-vlm-agents-course-template) (its history is merged).
Its starter files are added as they are: `src/agent_project/` (`llm.py`, `tracing.py`), `tests/test_setup.py`,
`.env.example`, `data/`, `evidence/`, `traces/`, `LICENSE`. The app's own structure is unchanged. The agent lives in
`agent/` and uses only the local Qwen model through Ollama - the template's OpenRouter client is not used.
Evaluation results are in `eval/results/`, traces in `traces/`.

## Overview

A local assistant in a chat window that finds your subscriptions and suggests which ones to cancel.
It collects them from the browser history, PDF invoices, photos and screenshots, and from manual entries. Then it
computes the cost and shows two saving variants: balanced and thriftier.

The language model runs on your computer and your data is not sent anywhere. The project rule is:
**Python decides, the model only helps**. Totals, rules and the choice of services are computed by code, so the app
also works without a model. The agent only recommends and never cancels anything.

## Running

**Windows / Linux** - the launcher is built once (any Python will do):

```
python -m pip install pyinstaller
python launcher/build.py
```

This produces `SubscriptionAgent.exe` (Windows) or `SubscriptionAgent` (Linux). On the first start the launcher
downloads uv, Python, the dependencies, the Ollama engine and the models into `runtime/`. Later starts open the app
right away.

**While working on the code:**

```
uv sync
uv run main.py
```

On the start screen choose "Start" (full version) or "Demo" (sample data).

`uv` not installed? `winget install astral-sh.uv` (or see https://docs.astral.sh/uv/), then open a new terminal.

## Agent (course work)

The agent is separate from the desktop app: it runs from its own command line over the fixed case in
`eval/fixtures/` and does not change the app's flow.

```
uv run python -m agent ask "Does TuneBox renew automatically?"                # bounded agent loop (Meeting 1)
uv run python -m agent ask "Which of my subscriptions overlap?" --tools mcp   # tools through the MCP server (Meeting 2)
uv run python -m mcp_server.server                                            # the MCP server alone (stdio)
uv run python -m agent ask "How do I cancel CloudVault?" --mode graph         # LangGraph + FastEmbed (Meeting 3)
uv run python -m agent vision tests/eval/data/email_xbox.png                  # visual next action (Meeting 4)
```

The agent uses Ollama with Qwen when it is reachable (`SUBAGENT_LLM_BASE_URL`, default `http://127.0.0.1:11434`);
when no Ollama runs, it starts the app's own Ollama from `runtime/` (downloading it and the model only if missing).
`--offline` uses the deterministic policy instead. FastEmbed downloads `BAAI/bge-small-en-v1.5` (~70 MB) on first use;
`SUBAGENT_EMBEDDER=hashing` forces the offline embedder. OCR in the visual path uses Tesseract when installed.

**Evaluation**

```
uv run python -m eval.run_eval              # 13 questions (4 unanswerable): loop, loop via MCP, graph
uv run python -m eval.run_vision_eval       # 9 images incl. a prompt injection
uv run python -m eval.run_app_eval          # the app's agent loop: 7 cases / 15 runs (normal x3, ambiguous,
                                            # tool failure, prompt injection, unauthorized action); add --backend ollama
uv run python -m pytest tests/agent         # agent guarantees: budget, validation, duplicates, grounding, gate, MCP
```

Committed results and traces come from the offline backend; on a machine with Ollama the commands above add model
runs labelled with the model name. See [docs/report.md](docs/report.md) for what the numbers do and do not show.

## Structure and tech stack

**Stack**

- **Python 3.11-3.13**, dependencies and environment: **uv**, launcher: **PyInstaller**
- **Interface:** **NiceGUI** (chat window), **pywebview** (native window on Windows, a browser elsewhere)
- **Models:** **Ollama** running locally, **Qwen 3.5** (2B / 4B / 9B matched to the hardware, also reads images),
  **bge-m3** (search in terms of service)
- **Agent:** **LangGraph** (workflow), **FastEmbed** (retrieval), **MCP** Python SDK (local server)
- **Data and validation:** **Pydantic**, **SQLite**, **NumPy**
- **Files:** **pypdf**, **pypdfium2**, **Pillow** + **pillow-heif**
- **Other:** **requests**, **psutil**, **pytest**

**Structure**

```
main.py          app start and the conversation flow
agent/           agent loop, policies, LangGraph workflow, retrieval, visual path, prompts, CLI
mcp_server/      local MCP server (stdio, read-only tools)
eval/            fixed evaluation case, questions, runners, results
docs/            report, architecture, deliverables index, failure case
traces/          committed traces of evaluation runs
launcher/        launcher (uv -> Python -> main.py), build.py, make_icon.py
config/          settings.toml (settings), services.toml (service catalog)
core/            data models, settings, paths, tool registry, selfcheck, fuzzy logic
tools/scripts/   21 tools - one file or package = one tool
tools/hooks/     around every tool: validation, cache, anonymisation, logs, progress
llm/             Ollama handling, client, model tasks (tasks/), prompts
demo/            demo version: sample data and a statement PDF
ui/              chat window and components
tests/           tools/ (on every start), core/, agent/, eval/ (model evaluation), user/
data/            your data - database, uploaded files, terms of service
cache/           can be deleted at any time
runtime/         uv, Python, Ollama, models
logs/            application, selfcheck and Ollama logs
```

## Additional information

### How it works

Two models with different roles: a fast **pipeline model** (narrow tasks and the reasoning inside the agent's tools)
and a larger **agent model** (plans the agent loop). `llm.model` / `llm.agent_model` = `auto` picks them for the
hardware (e.g. 9B agent + 4B pipeline; on weak hardware both 2B).

**Pipeline (fixed order, steps 1-6)**

1. **Preparing** - every tool is tested, Ollama is checked, missing models are downloaded.
2. **Browser history** (yes / no) - Brave, Edge and Vivaldi export it through a temporary extension, other browsers
   are read from files. Catalog services go straight to the list; unknown domains are judged by the pipeline model
   **with RAG** - each domain carries the most similar known services retrieved from the catalog. Services that also
   work for free go to the question "do you pay for them?".
3. **Invoices, photos, screenshots** - the model reads the amounts, Python checks that every amount is in the document.
4. **Manual adding** - several items at once.
5. **Summary** - an editable list and a table of monthly and yearly costs. In the background the **session RAG
   index** is built: the subscriptions, their catalog entries and their terms of service.
6. **Two goal suggestions** from the pipeline model - or the user's own words.

**Agent loop (from the goal on - `agent/planner.py`)**

7. The agent model gets the goal and the session and works with tools through the **MCP server**
   (`mcp_server/session_server.py`): `list_subscriptions`, `group_services` (pipeline model), `compare_value`
   (PLN per active day, cheaper plans, what the platform offers), `search_terms` (RAG), `web_search` (allowed sources
   only: Wikipedia and the services' own sites), `evaluate_scenario` (Python computes savings and rule violations).
8. **ask_user** - the agent decides whether it needs more detail; if so, it defines 1-5 variables itself (question +
   short description) and the user answers each on the fixed slider scale. At most once.
9. **finish** - 1-3 scenarios. Python accepts them only when each covers every subscription, cancels something,
   differs from the others in what is cancelled, passed `evaluate_scenario` without violations and uses only numbers
   from tool results; otherwise the problems go back to the agent. Without a model the same loop runs on rules.
10. **Start over** - back to the goal or from scratch.

### Demo version

The whole flow on made-up data, without reading history or files from your computer. The history, the bank
statement (`demo/statement_scan.pdf`, generated by `demo/make_statement.py`) and the manual entries are prepared in
advance; the analysis works as in the full version.

### Flags

```
--browser          browser instead of the native window
--headless         browser without opening it automatically
--port N           server port
--no-llm           no model, rules only
--selfcheck-only   tool tests only
--skip-selfcheck   start without the tool tests
--diag-history     browser history read diagnostics
```

The launcher passes them on, e.g. `SubscriptionAgent.exe --no-llm`.

### Settings

Settings are in `config/settings.toml`. The most important ones:

- `llm.mode` - `local`, `external` or `off`
- `llm.model` - `auto` or any Ollama model
- `ui.window` - `auto`, `native` or `browser`
- `history.since_days` - how many days of history to use
- `terms.fetch_online` - downloading terms of service from the internet

The variables `SUBAGENT_LLM_MODE`, `SUBAGENT_LLM_BASE_URL` and `SUBAGENT_UI_WINDOW` override the file.

### Testing

```
python -m pytest tests/tools tests/core tests/agent
python -m tests.eval.run --models qwen3.5:4b      # model evaluation of the pipeline tasks on sample documents
```

Tests in `tests/tools/` run at every application start. A tool that fails its test is disabled; if it is a critical
tool, the application does not start.

### Limitations

- Prices in the service catalog are approximate - you confirm amounts on the list.
- Only the first 3 pages of a PDF are read.
- Resuming an interrupted session is not ready yet.
- On macOS Ollama has to be installed manually.
