# SubscriptionAgent

A local chat assistant that finds your subscriptions and suggests which ones to cancel.
It collects them from your browser history, PDF invoices, photos and screenshots, and from manual entries. It then
calculates the cost and shows two ways to save: a balanced option and a more aggressive one.

The language model runs on your computer, and your data is never sent anywhere. The project follows one rule:
**Python decides, the model only helps**. Totals, rules and service selection are calculated in code, so the app
also works without a model. The agent only recommends and never cancels anything.

## Getting started

**Windows / Linux** – the launcher is built once (any Python will do):

```
python -m pip install pyinstaller
python launcher/build.py
```

This produces `SubscriptionAgent.exe` (Windows) or `SubscriptionAgent` (Linux). On first start, the launcher
downloads uv, Python, the dependencies, the Ollama engine and the models into `runtime/`. On later starts it opens
the app right away.

**While working on the code:**

```
uv run main.py
```

On the start screen, choose “Start” (full version) or “Demo” (sample data).

## Structure and tech stack

**Stack**

- **Python 3.11–3.13**, dependencies and environment: **uv**, launcher: **PyInstaller**
- **Interface:** **NiceGUI** (chat window), **pywebview** (native window on Windows, a browser on other systems)
- **Models:** **Ollama** running locally, **Qwen 3.5** (2B / 4B / 9B chosen to match your hardware, also reads images),
  **bge-m3** (search in terms of service)
- **Data and validation:** **Pydantic**, **SQLite**, **NumPy**
- **Files:** **pypdf**, **pypdfium2**, **Pillow** + **pillow-heif**
- **Other:** **requests**, **psutil**, **pytest**

**Structure**

```
main.py          app start-up and conversation flow
launcher/        launcher (uv → Python → main.py), build.py, make_icon.py
config/          settings.toml (settings), services.toml (service catalogue)
core/            data models, settings, paths, tool registry, self-check, fuzzy logic
tools/scripts/   21 tools – one file or package = one tool
tools/hooks/     around every tool: validation, cache, anonymisation, logs, progress
llm/             Ollama handling, client, model tasks (tasks/), prompts
demo/            demo version: sample data and a PDF bank statement
ui/              chat window and components
tests/           tools/ (run on every start), core/, eval/ (model evaluation), user/
data/            your data – database, uploaded files, terms of service
cache/           safe to delete at any time
runtime/         uv, Python, Ollama, models
logs/            app, self-check and Ollama logs
```

## More information

### How it works

1. **Preparation** – every tool is tested, Ollama is checked and missing models are downloaded.
2. **Browser history** – Brave, Edge and Vivaldi export it through a temporary extension. Other browsers
   (Chrome, Firefox, Opera…) are read from their files. Paid services go straight onto the list. Services that
   also have a free tier (e.g. YouTube, Spotify) go to a “do you pay for this?” question.
3. **Invoices, photos, screenshots** – the model reads the amounts, and Python checks that each amount actually
   appears in the document.
4. **Manual entry** – several items at once.
5. **Summary** – edit the list and see a table of monthly and yearly costs.
6. **Goal and sliders** – what matters to you: value for money, usage, overlapping services, avoiding penalties, price.
7. **Analysis** – two options, each a Remove / Keep list with a reason next to every service.
8. **Start over** – go back to your preferences or start from scratch.

### Demo version

The whole flow on made-up data, without reading the history or files on your computer. The history, a bank
statement (`demo/wyciagi_subskrypcje_skan.pdf`) and manual entries are prepared in advance. The analysis works
just like in the full version. After the result you can restart the demo, go back to your preferences or switch
to the full version.

### Flags

```
--browser          browser instead of the native window
--headless         browser without opening it automatically
--port N           server port
--no-llm           no model, rules only
--selfcheck-only   run the tool tests only
--skip-selfcheck   start without the tool tests
--diag-history     diagnostics for reading browser history
```

The launcher passes them on, e.g. `SubscriptionAgent.exe --no-llm`.

### Settings

Settings live in `config/settings.toml`. The most important ones:

- `llm.mode` – `local`, `external` or `off`
- `llm.model` – `auto` or any Ollama model
- `ui.window` – `auto`, `native` or `browser`
- `history.since_days` – how many days of history to use
- `terms.fetch_online` – download services' terms of service from the internet

The `SUBAGENT_LLM_MODE`, `SUBAGENT_LLM_BASE_URL` and `SUBAGENT_UI_WINDOW` environment variables override the file.

### Tests

```
python -m pytest tests/core                      # downloads, history, demo
python -m tests.eval.run --models qwen3.5:4b     # evaluate a model on sample documents
```

The tests in `tests/tools/` run every time the app starts. A tool that fails its test is disabled. If it's a
critical tool, the app doesn't start.

### Limitations

- Prices in the service catalogue are approximate – you confirm the amounts on the list.
- Only the first 3 pages of a PDF are read.
- Resuming an interrupted session isn't supported yet.
- On macOS, Ollama has to be installed manually.
