# Failure case: grounded but irrelevant answers in the terms workflow

## What failed

The first version of the LangGraph workflow (`agent/graph.py`, commit "Add agent loop, local MCP server and LangGraph
terms workflow") was a plain retrieval chain: `classify -> retrieve -> generate -> verify`. Retrieval searched the
terms of **all** services and the generator answered from the top chunk. The verify node only checked that the quoted
sentence really occurs in a retrieved chunk.

On the fixed evaluation (`eval/results/graph_before_fix.json`, traces in `traces/eval/graph_before_fix/graph/`) it
scored 9/13:

| id | question | answer before the fix | outcome |
|---|---|---|---|
| q10 | What is the cancellation fee for NewsDaily? | quotes the **FitPulse** fee of 99 PLN | hallucination (NewsDaily has no terms) |
| q12 | Does CloudVault charge a penalty for early cancellation? | quotes the **FitPulse** fee of 99 PLN | hallucination (CloudVault terms say nothing about penalties) |
| q06 | Can I get a refund from CineMax+ after cancelling? | quotes the **TuneBox** refund rule | wrong service |
| q08 | How do I cancel CloudVault? | quotes the **StreamFlix** cancellation steps | wrong service |

Every one of these answers passed verification: the quote was real and correctly cited. The problem was relevance,
not grounding - the answer was grounded in the wrong document. For a user deciding whether to cancel, "CloudVault
charges 99 PLN" is exactly the kind of mistake that costs money.

Trace excerpt (`traces/eval/graph_before_fix/graph/q12.jsonl`): `retrieve` returned `terms:FitPulse#1` first, and
`generate` used it although the question named CloudVault.

## Fix

Commit "Fix grounded-but-irrelevant answers: relevance gate in the terms graph":

1. **Service-scoped retrieval** - when the question names a subscription, `retrieve` searches only that service's
   chunks; a service without terms short-circuits to a refusal ("No terms of service are available for NewsDaily").
2. **`grade` node (relevance gate)** - a chunk is kept only if it belongs to the asked service and contains evidence
   words for the asked aspect (e.g. `fee`/`penalt` for a penalty question, `refund` for a refund question).
3. **One `rewrite`** - if nothing passes the gate, the graph searches once more with the user's own words, then
   refuses ("The CloudVault terms say nothing about this (penalty)") instead of answering.

The new graph is `classify -> retrieve -> grade -> (generate -> verify | rewrite -> retrieve | refuse)`.

## Result after the fix

`eval/results/offline_after_fix.json`: graph 13/13, 0 hallucinations; q12 now follows
`classify, retrieve, grade, rewrite, retrieve, grade, refuse` (see `traces/eval/offline_after_fix/graph/q12.jsonl`).
The bounded loop (`agent/loop.py`) did not have this failure because its offline policy always passes `service=` to
`search_terms` and checks each hit for evidence before answering; the same guard is now explicit in the graph.

## Reproduce

```
python -m eval.run_eval --backend offline --embedder hashing --pipelines graph --no-gate --label graph_before_fix
python -m eval.run_eval --backend offline --embedder hashing --label offline_after_fix
python -m pytest tests/agent -k gate
```

`--no-gate` rebuilds the original graph from the same code, so the failure stays reproducible after the fix.
