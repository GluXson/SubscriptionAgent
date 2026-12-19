"""Who chooses the next tool in the agent loop.

LLMPolicy  - the local model (Qwen via Ollama) returns a Decision as schema-constrained JSON.
RulePolicy - a deterministic offline policy with the same interface; it also reacts to observations
             (e.g. an empty search makes it reformulate once, then refuse). Used when no model is reachable and
             as the per-step fallback when the model returns invalid JSON twice.
"""

from __future__ import annotations

import json
from typing import Protocol

from agent import answers, intent
from agent.llm import backend_name, chat_json, prompt
from agent.schemas import TOOL_ARGS, Decision, Observation
from llm.client import LLMError

History = list[tuple[Decision, Observation]]

TOOL_SPECS = {
    "list_subscriptions": "List all of the user's subscriptions with price, period, category, last use and whether terms are available.",
    "get_subscription": "Details of one subscription by name (also says when it is not one of the user's subscriptions).",
    "cost_summary": "Monthly and yearly cost of the given subscriptions (names) or of all of them (empty list).",
    "find_overlaps": "Groups of subscriptions that serve the same need (e.g. two video streaming services).",
    "search_terms": "Semantic search in the terms of service; returns chunks with ids and scores. Use service= to stay in one document.",
    "answer": "Finish with an answer grounded in the observations; cite observation ids (obs-N) or chunk ids.",
    "refuse": "Finish without an answer when the data does not contain it. Prefer this to guessing.",
}


class PolicyError(RuntimeError):
    pass


class Policy(Protocol):
    name: str

    def decide(self, question: str, history: History, steps_left: int) -> tuple[Decision, dict]: ...


def _last(history: History, tool: str) -> Observation | None:
    for decision, observation in reversed(history):
        if decision.tool == tool and observation.ok:
            return observation
    return None


def _count(history: History, tool: str) -> int:
    return sum(1 for decision, _ in history if decision.tool == tool)


class RulePolicy:
    name = "offline-rules"

    def decide(self, question: str, history: History, steps_left: int) -> tuple[Decision, dict]:
        listing = _last(history, "list_subscriptions")
        if listing is None:
            return Decision(thought="Ground the question in the user's actual subscriptions first.",
                            tool="list_subscriptions"), {}
        names = [s["name"] for s in listing.content["subscriptions"]]
        info = intent.analyse(question, names)

        def refuse(reason: str) -> tuple[Decision, dict]:
            return Decision(thought="The data cannot answer this.", tool="refuse", args={"reason": reason}), {}

        def answer(text: str, *cites: str) -> tuple[Decision, dict]:
            return Decision(thought="The observations contain the answer.", tool="answer",
                            args={"text": text, "citations": list(cites)}), {}

        if info.intent == "future":
            return refuse("I can only answer from your current records; they contain no future prices or plans.")
        if info.unknown_names and not info.services:
            return refuse(f"{', '.join(info.unknown_names)} is not one of your subscriptions, so I have no data about it.")
        if info.intent == "unknown":
            return refuse("I can answer questions about the cost, use, overlaps and terms of your subscriptions only.")

        if info.intent == "list":
            return answer(answers.listing(names), listing.id)

        if info.intent == "cost":
            costs = _last(history, "cost_summary")
            if costs is None:
                return Decision(thought="Compute the cost with the report tool.", tool="cost_summary",
                                args={"names": info.services}), {}
            return answer(answers.cost(costs.content, info.wants_yearly, bool(info.services)), costs.id)

        if info.intent == "overlap":
            overlaps = _last(history, "find_overlaps")
            if overlaps is None:
                return Decision(thought="Group subscriptions by the need they serve.", tool="find_overlaps"), {}
            return answer(answers.overlaps(overlaps.content), overlaps.id)

        if info.intent == "usage":
            if not info.services:
                return refuse("Please name the subscription you are asking about.")
            details = _last(history, "get_subscription")
            if details is None:
                return Decision(thought="Look up the usage of this subscription.", tool="get_subscription",
                                args={"name": info.services[0]}), {}
            text = answers.usage(details.content)
            if text is None:
                return refuse(f"There is no usage data for {details.content.get('name')}.")
            return answer(text, details.id)

        # terms
        if not info.services:
            return refuse("Please name the subscription whose terms you are asking about.")
        service = info.services[0]
        searches = [(d, o) for d, o in history if d.tool == "search_terms"]
        for decision, observation in searches:
            for hit in observation.content.get("hits", []) if observation.ok else []:
                sentence = intent.best_sentence(info.aspect, hit["text"])
                if sentence:
                    return answer(answers.quote(service, sentence), hit["id"])
        if searches and searches[-1][1].ok and searches[-1][1].content.get("note"):
            return refuse(searches[-1][1].content["note"])
        if len(searches) == 0:
            return Decision(thought=f"Search the {service} terms for the {info.aspect} rules.", tool="search_terms",
                            args={"query": intent.ASPECT_QUERIES[info.aspect], "service": service, "k": 3}), {}
        if len(searches) == 1:
            return Decision(thought="No chunk supports an answer - reformulate with the user's own words.",
                            tool="search_terms", args={"query": question, "service": service, "k": 5}), {}
        return refuse(f"The {service} terms say nothing about this ({info.aspect.replace('_', ' ')}).")


class LLMPolicy:
    def __init__(self, client, fallback: Policy | None = None):
        self.client = client
        self.name = backend_name(client)
        self.fallback = fallback

    def decide(self, question: str, history: History, steps_left: int) -> tuple[Decision, dict]:
        payload = {
            "question": question,
            "steps_left": steps_left,
            "tools": {name: {"description": TOOL_SPECS[name], "args": TOOL_ARGS[name].model_json_schema()}
                      for name in TOOL_SPECS},
            "history": [{"decision": d.model_dump(), "observation": {
                "id": o.id, "ok": o.ok, "error": o.error,
                "content": json.loads(json.dumps(o.content, default=str))}} for d, o in history],
        }
        from agent.llm import usage_mark, usage_since

        mark = usage_mark(self.client)
        try:
            decision, raws, errors = chat_json(self.client, prompt("agent_loop"), payload, Decision,
                                               task="agent_loop", max_tokens=500)
            return decision, {"raw": raws[-1], "schema_errors": errors, "usage": usage_since(self.client, mark)}
        except LLMError as error:
            if self.fallback is None:
                raise PolicyError(str(error)) from error
            decision, _ = self.fallback.decide(question, history, steps_left)
            return decision, {"fallback": self.fallback.name, "llm_error": str(error)}
