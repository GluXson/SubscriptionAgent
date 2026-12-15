# SubscriptionAgent - project report

**Author:** Jakub Glugla, album number S495659

## Problem

People lose track of subscriptions. SubscriptionAgent runs entirely on the user's computer: it collects
subscriptions from browser history, invoices and screenshots, computes costs and proposes what to cancel. The design
rule is *Python decides, the model only helps*: the local model (Qwen 3.5 via Ollama) proposes, deterministic code
validates and computes, and nothing is ever cancelled automatically.

## What was built during the course

1. **Bounded agent loop (Meeting 1).** The original app was a fixed pipeline. `agent/loop.py` adds a loop in which
   the model chooses the next read-only tool as Pydantic-validated JSON (`Decision`). Tool results drive the next
   step: an invalid argument comes back as an observation, an empty terms search triggers one reformulation and then
   a refusal, a missing service leads to a refusal. Python enforces a 6-step budget, a duplicate-call guard and a
   grounding check (citations must exist, every number must appear in an observation). The agent is kept
   separate from the desktop app (its own CLI, `python -m agent`); the app's pipeline is unchanged.
2. **Local MCP server (Meeting 2).** `mcp_server/server.py` exposes the five tools over stdio with `readOnlyHint`;
   the loop can use them through `--tools mcp` and gets identical results (13/13).
3. **LangGraph + FastEmbed (Meeting 3).** `agent/graph.py` answers terms-of-service questions:
   classify -> retrieve (FastEmbed, `bge-small-en-v1.5`) -> grade -> generate -> verify, with rewrite and refuse
   branches.
4. **Visual path (Meeting 4).** `agent/vision.py` sends an image to the vision model, which proposes one `NextAction`
   (`add_subscription` / `ask_user` / `ignore`). The schema has no cancel or pay action. The amount must appear in
   the evidence (and in OCR text when available); rejected proposals are fed back up to three times; adding always
   requires the user's confirmation.

## Evaluation

The fixed case (`eval/fixtures/case.json`) has six fictional services and synthetic terms, so results are
reproducible and no real company's terms are misquoted. 13 questions (`eval/questions.jsonl`): 9 answerable (cost,
overlap, usage, notice, renewal, refund, penalty, cancellation) and **4 unanswerable** (no terms for the service,
a service the user does not have, terms that do not mention the topic, a future price). A refusal is the correct
answer to an unanswerable question; an answer to one counts as a hallucination.

| run | pipeline | accuracy | answerable | unanswerable refused | hallucinations |
|---|---|---|---|---|---|
| graph_before_fix | graph | 0.69 | 7/9 | 2/4 | 2 |
| offline_after_fix | loop | 1.00 | 9/9 | 4/4 | 0 |
| offline_after_fix | loop via MCP | 1.00 | 9/9 | 4/4 | 0 |
| offline_after_fix | graph | 1.00 | 9/9 | 4/4 | 0 |

Visual path, 9 images including a prompt-injection message: 7 correct, 2 safe misses (asked instead of adding),
0 unsafe, 0 automatic changes.

**Limits of these numbers.** The committed runs use the offline backend (deterministic policy, hashing embedder,
Tesseract OCR), because the build machine could not download model weights. The offline policy was written
together with this question set, so 13/13 shows that the loop, guards, MCP transport and graph work end to end -
not that the approach generalises. The meaningful comparison is before vs after the fix on the same backend.
`python -m eval.run_eval` and `python -m eval.run_vision_eval` rerun everything with Qwen and FastEmbed and write
results and traces next to the offline ones. Real Qwen traces of the original pipeline are in
`traces/legacy_pipeline/`.

## Failure and fix

The first graph searched all terms and answered from the top chunk; verification only checked that the quote was
real. Asked "Does CloudVault charge a penalty for early cancellation?", it quoted the **FitPulse** 99 PLN fee - a
grounded but irrelevant answer (2 hallucinations, 2 wrong-service answers). The fix scopes retrieval to the asked
service, adds a `grade` node that keeps only chunks with evidence for the asked aspect, rewrites once and otherwise
refuses. Details, traces and reproduction commands: `docs/failure_case.md`.

## Trust and safety

All input (text, images, history, terms) is data, not instructions. The model only proposes schema-validated JSON;
tools are read-only; the MCP server runs over stdio without a network port; adding a subscription from an image
needs confirmation; traces are redacted and personal traces are git-ignored. See `docs/architecture.md`.

## Lessons and next steps

Grounding is not relevance: a citation check passed every wrong answer. Cheap structural gates (service scope,
aspect evidence) fixed what a better prompt would only have made less likely. Next: run the evaluation with Qwen
(2B/4B/9B) and FastEmbed and compare with the offline baseline, extend the question set with paraphrases the
offline policy was not written for, and use the visual path in the app's upload step.
