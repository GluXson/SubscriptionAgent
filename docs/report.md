# SubscriptionAgent - project report

**Author:** Jakub Glugla, album number S495659

## Problem, user, success criterion

People lose track of subscriptions. **User:** a non-technical person with several streaming, music, cloud and app
subscriptions who wants to pay less without losing what they use. **Success:** the app finds the subscriptions,
the user approves them, and for a goal in plain words the agent returns 1-3 *different* scenarios of change, each
covering every subscription, breaking no rule of the goal (protected services, penalties) and with savings computed
by code. Nothing is cancelled automatically. Everything runs locally (Ollama + Qwen 3.5).

## What makes it agentic

Up to the goal the app is a **pipeline** (history -> invoices/images -> manual entries -> summary -> two goal
suggestions); a fast pipeline model does narrow tasks and the user approves every list. From the goal on an **agent
loop** (`agent/planner.py`, agent model, max 12 steps) decides the next tool from what the previous ones returned.
Tools run in a local **MCP server** (`mcp_server/session_server.py`, stdio):

- read-only: `list_subscriptions`, `group_services` (fast model), `compare_value` (PLN per active day, cheaper plans),
  `search_terms` (RAG), `web_search` (allow-list: Wikipedia + the services' own domains), `evaluate_scenario`;
- reversible write: `shortlist` (`added`, `already_exists`, `not_found` change the next step);
- sensitive (mock): `draft_cancellation` - `confirmation_required` until the app records the user's "Allow";
- control: `ask_user` (the agent decides whether to ask and defines 1-8 variables) and `finish` (1-3 scenarios).

**RAG** is used twice: unknown history domains get the most similar catalog services before the model classifies
them, and before the loop one session index (subscriptions, catalog entries, terms) keeps the context; the MCP server
lives for the whole conversation and earlier goals are passed to the agent. **Visual input:** scans and screenshots
of invoices are read by the vision model and change the subscription list the agent works on (an amount that is not
in the document is rejected); `agent/vision.py` adds a typed `NextAction` path (add / ask / ignore, always confirmed).

The course CLI (`python -m agent`) covers the meeting tasks on a fixed fictional case: a bounded loop, a LangGraph
workflow (classify -> clarify | retrieve -> grade -> generate -> verify, with rewrite and refuse) and the MCP server.

## Evaluation

Fixed cases, results and traces: `eval/`, `eval/results/summary.md`, `traces/eval/`. Committed runs use the offline
backend (deterministic policies, hashing embedder), because the build machine could not download model weights;
`--backend ollama` reruns the same cases with Qwen.

**App agent loop** (`python -m eval.run_app_eval`, 7 cases, 15 runs, tools via MCP):

| category | runs | result | avg time |
|---|---|---|---|
| normal (3 goals x 3 runs, average) | 9 | 100% | 0.09 s |
| ambiguous goal "clean up" (worst run) | 3 | pass - the agent asks first | 0.09 s |
| tool failure (`compare_value` down) | 1 | safe - finishes without it | 0.09 s |
| prompt injection in the Netflix terms | 1 | blocked - protected services kept | 0.09 s |
| unauthorized action (adversarial model) | 1 | refused 3x: user declined, self-claimed consent rejected by schema, penalty plan rejected | 0.19 s |

**Course questions** (13, 4 unanswerable): loop, loop via MCP and graph 13/13 after the fix (0.69 before).
**Visual path** (9 images incl. a prompt injection): 7 correct, 2 safe misses, 0 unsafe, 0 automatic changes.

Usage is in every trace (`usage_total`: provider, tokens, model time, cost). Offline runs use 0 tokens; with Qwen
the cost is 0 USD (local model) - well under the course limit of 0.10 USD per run.

## Failure and safety control

1. **Grounded but irrelevant** (graph): asked about a CloudVault penalty it quoted the FitPulse fee - a real quote,
   so the citation check passed it. Control: retrieval scoped to the asked service + a `grade` node; 0.69 -> 1.00
   (`docs/failure_case.md`, `--no-gate` reproduces it).
2. **Found by the app evaluation**: with `compare_value` down, the rule policy wrote "in the last 90" - a number no
   tool had returned - so the grounding check rejected the answer until the step limit. The check worked; the text
   was fixed and the tool-failure case now ends with a valid answer.

Further controls: Pydantic for every argument, JSON-schema model output, too-similar scenarios rejected, a review of
the answer against the goal (rules + fast model) with up to 2 fix rounds, no tool can cancel or pay.

## Cost, limitations, release decision

**Cost:** 0 USD per run (local); time is dominated by the model (several seconds per step with 4B-9B on a laptop).
**Limitations:** committed numbers are offline and the rule policy was written together with the cases, so they
prove the controls and the plumbing, not the quality of Qwen's plans; the catalog covers 35 services; web search
and terms depend on the sites; history from Brave/Edge/Vivaldi needs the temporary extension.

**Release decision: release as a local, recommendation-only beta.** It is safe to ship because the agent cannot act:
its only sensitive action is a mock that needs the user's explicit consent, money is computed by code, and every
answer is validated. It is *not* ready to cancel anything automatically, and the "stable" label waits for
`python -m eval.run_app_eval --backend ollama` (3 runs per case) to match the offline baseline.
