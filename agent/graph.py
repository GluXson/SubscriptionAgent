"""Meeting 3 - a LangGraph workflow that answers questions with FastEmbed retrieval over the terms of service.

    START -> classify --terms--> retrieve -> grade --relevant--> generate -> verify -> END
                    |                   ^        |--not relevant, 1st time--> rewrite --+
                    |                   +--------+--not relevant again / no terms--> refuse -> END
                    |--cost/usage/overlap/list--> facts -> END
                    +--unknown/future/unknown service--> refuse -> END

The grade node is the relevance gate added after the failure documented in docs/failure_case.md: retrieval is
limited to the asked service, and a chunk counts only if it contains evidence words for the asked aspect
(e.g. "fee"/"penalty" for a penalty question). gate=False rebuilds the original graph (retrieve -> generate) so
the failure can be reproduced: python -m eval.run_eval --pipelines graph --no-gate.

classify and generate use the local model when it is reachable (JSON-schema output), otherwise deterministic
rules (agent/intent.py) and an extractive answer. Every node appends to state["steps"], which is written to the trace.
"""

from __future__ import annotations

import time
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from pydantic import BaseModel, Field

from agent import answers, intent
from agent.llm import backend_name, chat_json, prompt
from agent.schemas import AgentResult
from agent.toolbox import LocalToolbox
from agent.tracing import Tracer
from llm.client import LLMError


class GraphState(TypedDict, total=False):
    question: str
    intent: str
    aspect: str | None
    service: str | None
    unknown: list[str]
    wants_yearly: bool
    query: str
    hits: list[dict]
    attempts: int
    refusal: str
    answer: str
    citations: list[str]
    status: str
    steps: list[dict]


class Classification(BaseModel):
    intent: Literal["terms", "cost", "usage", "overlap", "list", "future", "unknown"]
    service: str | None = Field(default=None, description="Exact subscription name from the list, or null")
    aspect: Literal["notice", "penalty", "refund", "renewal", "cancel_method"] | None = None


class Grounded(BaseModel):
    answer: str = Field(min_length=3, max_length=500)
    quote: str = Field(description="One sentence copied verbatim from the chunk")
    chunk_id: str


class TermsGraph:
    def __init__(self, toolbox: LocalToolbox, client=None, tracer: Tracer | None = None, gate: bool = True,
                 min_score: float = 0.0):
        self.toolbox = toolbox
        self.gate = gate
        self.min_score = min_score
        self.client = client
        self.backend = backend_name(client)
        self.tracer = tracer
        self.names = toolbox.case.names()
        self.app = self._build()

    # --- helpers ---
    def _step(self, state: GraphState, node: str, started: float, **fields) -> list[dict]:
        entry = {"node": node, "ms": round((time.perf_counter() - started) * 1000, 1), **fields}
        if self.tracer:
            self.tracer.event("node", **entry)
        return [*state.get("steps", []), entry]

    # --- nodes ---
    def classify(self, state: GraphState) -> GraphState:
        started = time.perf_counter()
        info = intent.analyse(state["question"], self.names)
        result = {"intent": info.intent, "aspect": info.aspect, "unknown": info.unknown_names,
                  "service": info.services[0] if info.services else None, "wants_yearly": info.wants_yearly}
        source = "rules"
        if self.client is not None:
            try:
                parsed, _, _ = chat_json(self.client, prompt("graph_classify"),
                                         {"question": state["question"], "subscriptions": self.names},
                                         Classification, task="graph_classify", max_tokens=200)
                service = parsed.service if parsed.service in self.names else None
                result.update(intent=parsed.intent, aspect=parsed.aspect or result["aspect"], service=service)
                source = self.backend
            except LLMError as error:
                source = f"rules (model failed: {error})"
        if result["intent"] == "terms" and result["aspect"] is None:
            result["aspect"] = intent.detect_aspect(state["question"])
        return {**result, "steps": self._step(state, "classify", started, source=source, **result)}

    def clarify(self, state: GraphState) -> GraphState:
        """Ambiguous intent: a question about terms that names no subscription - ask instead of guessing."""
        started = time.perf_counter()
        with_terms = [n for n in self.names if n in self.toolbox.case.terms]
        question = f"Which subscription do you mean? I have terms of service for: {', '.join(with_terms)}."
        return {"status": "needs_clarification", "answer": question, "citations": [],
                "steps": self._step(state, "clarify", started, options=with_terms)}

    def refuse(self, state: GraphState) -> GraphState:
        started = time.perf_counter()
        if state.get("intent") == "future":
            reason = "I can only answer from your current records; they contain no future prices or plans."
        elif state.get("unknown") and not state.get("service"):
            reason = f"{', '.join(state['unknown'])} is not one of your subscriptions, so I have no data about it."
        else:
            reason = state.get("refusal") or "The data does not contain an answer to this question."
        return {"status": "refused", "answer": reason, "citations": [],
                "steps": self._step(state, "refuse", started, reason=reason)}

    def facts(self, state: GraphState) -> GraphState:
        started = time.perf_counter()
        kind, service = state["intent"], state.get("service")
        if kind == "cost":
            data = self.toolbox.call("cost_summary", {"names": [service] if service else []})
            text = answers.cost(data, state.get("wants_yearly", False), bool(service))
        elif kind == "overlap":
            text = answers.overlaps(self.toolbox.call("find_overlaps", {}))
        elif kind == "usage" and service:
            text = answers.usage(self.toolbox.call("get_subscription", {"name": service}))
        elif kind == "list":
            text = answers.listing(self.names)
        else:
            text = None
        if text is None:
            return {"status": "refused", "answer": "The data does not contain an answer to this question.",
                    "citations": [], "steps": self._step(state, "facts", started, tool=kind, answered=False)}
        return {"status": "answered", "answer": text, "citations": [f"tool:{kind}"],
                "steps": self._step(state, "facts", started, tool=kind, answered=True)}

    def retrieve(self, state: GraphState) -> GraphState:
        started = time.perf_counter()
        query = state.get("query") or intent.ASPECT_QUERIES.get(state.get("aspect") or "", state["question"])
        service = state.get("service") if self.gate else None
        if service and service not in self.toolbox.case.terms:
            return {"query": query, "hits": [], "refusal": f"No terms of service are available for {service}.",
                    "steps": self._step(state, "retrieve", started, query=query, hits=[], note="no terms")}
        hits = self.toolbox.index.search(query, service=service, k=3 if not state.get("attempts") else 5)
        found = [h.model_dump() for h in hits]
        return {"query": query, "hits": found,
                "steps": self._step(state, "retrieve", started, query=query, embedder=self.toolbox.index.embedder.name,
                                    hits=[(h["id"], h["score"]) for h in found])}

    def generate(self, state: GraphState) -> GraphState:
        started = time.perf_counter()
        hits, aspect = state.get("hits", []), state.get("aspect")
        if not hits:
            return {"status": "refused", "answer": "No terms of service matched the question.", "citations": [],
                    "steps": self._step(state, "generate", started, answered=False)}
        if self.client is not None:
            try:
                parsed, _, _ = chat_json(self.client, prompt("graph_answer"),
                                         {"question": state["question"], "chunks": hits}, Grounded,
                                         task="graph_answer", max_tokens=300)
                return {"status": "answered", "answer": parsed.answer + f' ("{parsed.quote}")',
                        "citations": [parsed.chunk_id],
                        "steps": self._step(state, "generate", started, source=self.backend, chunk=parsed.chunk_id)}
            except LLMError:
                pass
        top = hits[0]
        sentence = intent.best_sentence(aspect, top["text"]) or top["text"].split("\n")[-1].strip()
        return {"status": "answered", "answer": answers.quote(top["service"], sentence), "citations": [top["id"]],
                "steps": self._step(state, "generate", started, source="extractive", chunk=top["id"])}

    def grade(self, state: GraphState) -> GraphState:
        """Relevance gate: keep only chunks of the asked service that contain evidence for the asked aspect."""
        started = time.perf_counter()
        service, aspect = state.get("service"), state.get("aspect")
        relevant = [h for h in state.get("hits", [])
                    if (not service or h["service"] == service) and h["score"] >= self.min_score
                    and intent.supports(aspect, h["text"])]
        attempts = state.get("attempts", 0) + (0 if relevant else 1)
        refusal = state.get("refusal") or (
            f"The {service or 'available'} terms say nothing about this ({(aspect or 'topic').replace('_', ' ')}).")
        return {"hits": relevant, "attempts": attempts, "refusal": refusal,
                "steps": self._step(state, "grade", started, kept=[h["id"] for h in relevant],
                                    dropped=[h["id"] for h in state.get("hits", []) if h not in relevant])}

    def rewrite(self, state: GraphState) -> GraphState:
        """One reformulation: search again with the user's own words instead of the aspect query."""
        started = time.perf_counter()
        return {"query": state["question"], "steps": self._step(state, "rewrite", started, query=state["question"])}

    @staticmethod
    def after_grade(state: GraphState) -> str:
        if state.get("hits"):
            return "generate"
        no_terms = (state.get("refusal") or "").startswith("No terms")
        return "rewrite" if state.get("attempts", 0) < 2 and not no_terms else "refuse"

    def verify(self, state: GraphState) -> GraphState:
        """The quoted text must be in a retrieved chunk and the cited chunk must exist."""
        started = time.perf_counter()
        if state.get("status") != "answered":
            return {"steps": self._step(state, "verify", started, skipped=True)}
        by_id = {h["id"]: h for h in state.get("hits", [])}
        problems = [f"unknown chunk {c}" for c in state.get("citations", []) if c not in by_id]
        quoted = state["answer"].split('"')[1] if state["answer"].count('"') >= 2 else ""
        if quoted and not any(quoted in h["text"] for h in by_id.values()):
            problems.append("the quote is not in the retrieved text")
        if problems:
            return {"status": "refused", "answer": "The draft answer failed verification: " + "; ".join(problems),
                    "citations": [], "steps": self._step(state, "verify", started, ok=False, problems=problems)}
        return {"steps": self._step(state, "verify", started, ok=True)}

    # --- wiring ---
    @staticmethod
    def route(state: GraphState) -> str:
        if state.get("intent") in ("future", "unknown"):
            return "refuse"
        if state.get("unknown") and not state.get("service"):
            return "refuse"
        if state.get("intent") == "terms" and not state.get("service"):
            return "clarify"
        return "retrieve" if state.get("intent") == "terms" else "facts"

    def _build(self):
        graph = StateGraph(GraphState)
        nodes = ["classify", "clarify", "refuse", "facts", "retrieve", "generate", "verify"]
        nodes += ["grade", "rewrite"] if self.gate else []
        for name in nodes:
            graph.add_node(name, getattr(self, name))
        graph.add_edge(START, "classify")
        graph.add_conditional_edges("classify", self.route, ["clarify", "refuse", "facts", "retrieve"])
        if self.gate:
            graph.add_edge("retrieve", "grade")
            graph.add_conditional_edges("grade", self.after_grade, ["generate", "rewrite", "refuse"])
            graph.add_edge("rewrite", "retrieve")
        else:
            graph.add_edge("retrieve", "generate")
        graph.add_edge("generate", "verify")
        for name in ("verify", "facts", "refuse", "clarify"):
            graph.add_edge(name, END)
        return graph.compile()

    def ask(self, question: str) -> AgentResult:
        if self.tracer:
            self.tracer.event("run_start", question=question, backend=self.backend, gate=self.gate,
                              embedder=self.toolbox.index.embedder.name)
        final = self.app.invoke({"question": question, "steps": []})
        status = final.get("status")
        result = AgentResult(question=question,
                             status=status if status in ("answered", "needs_clarification") else "refused",
                             answer=final.get("answer", ""), citations=final.get("citations", []),
                             steps=len(final.get("steps", [])), tools_used=[s["node"] for s in final.get("steps", [])],
                             backend=self.backend, run_id=self.tracer.run_id if self.tracer else "")
        if self.tracer:
            self.tracer.event("run_end", **result.model_dump())
        return result
