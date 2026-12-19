"""The app's agent loop - starts after the goal (the pipeline ends with the summary and two goal suggestions).

    goal + session (subscriptions, constraints, RAG index)
      -> [AGENT model decides -> Python validates -> tool via MCP / ask the user -> observation] x at most N
      -> finish: 1-3 scenarios, each checked by Python

Tools of the agent:
- ask_user (local): the agent decides IF it needs more detail. If so, it defines 1-8 variables itself - what each
  one is about (question) and a short description (help); the user answers each on the app's fixed 5-step scale
  (not necessarily ... mostly). At most once per run.
- list_subscriptions, group_services, compare_value, search_terms, web_search, evaluate_scenario: through the MCP
  server (mcp_server/session_server.py); the reasoning inside them is done by the fast pipeline model or by Python.
- finish (local): 1-3 scenarios of change. Python accepts them only when
  * every subscription is in exactly one of cancel / keep, all names are the user's,
  * each scenario cancels at least one service, and the scenarios differ in WHAT is cancelled (not just the text):
    identical or too similar cancel lists (Jaccard >= agent.max_similarity) are rejected,
  * every cancelled service has a short justification (why),
  * each scenario was checked with evaluate_scenario (same cancel list) and had no violations - the goal's hard
    rules (protected services, penalties) are met,
  * every number in the reasons appears in an observation (no invented money).
  A rejected finish goes back to the agent as an observation with the problems listed.
  After Python accepts it, the answer is REVIEWED (review_scenarios on the MCP server: rules + the fast pipeline
  model judge whether each scenario reaches the goal). Problems go back to the agent, which revises the answer -
  at most agent.review_rounds times; the run then ends with the best accepted answer and the remaining notes.
The model chooses how many scenarios (1-3). Earlier runs of the same conversation (another goal) are passed to the
agent as context; the MCP server stays up for the whole conversation.

Policies: AgentLLMPolicy (the agent model, JSON-schema output) and RulePolicy (deterministic, no model; also the
fallback when the agent model fails or runs out of steps).
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field, ValidationError

from agent.session import SessionData
from agent.tracing import Tracer
from core.models import Decision, Selection, Variant, Verification
from core.textutil import fold, numbers_in

REMOTE = ("list_subscriptions", "group_services", "compare_value", "search_terms", "web_search", "evaluate_scenario",
          "shortlist", "draft_cancellation")
SENSITIVE = ("draft_cancellation",)
LOCAL = ("ask_user", "finish")
AppTool = Literal["list_subscriptions", "group_services", "compare_value", "search_terms", "web_search",
                  "evaluate_scenario", "shortlist", "draft_cancellation", "ask_user", "finish"]
LEVELS = ["not necessarily", "rather not", "neutral", "rather yes", "mostly"]


# ---------------- schemas ----------------
class PlanDecision(BaseModel):
    thought: str = Field(default="", max_length=300, description="One short sentence: why this tool now")
    tool: AppTool
    args: dict[str, Any] = Field(default_factory=dict)


class NoArgs(BaseModel):
    model_config = {"extra": "forbid"}


class Variable(BaseModel):
    model_config = {"extra": "forbid"}
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{1,29}$", description="snake_case id of the variable")
    question: str = Field(min_length=8, max_length=140, description="What the variable is about, as a question")
    help: str = Field(min_length=3, max_length=160, description="Short description: what a high answer means")


MAX_QUESTIONS = 8


class AskUserArgs(BaseModel):
    model_config = {"extra": "forbid"}
    questions: list[Variable] = Field(min_length=1, max_length=MAX_QUESTIONS)


class CompareValueArgs(BaseModel):
    model_config = {"extra": "forbid"}
    names: list[str] = Field(min_length=1, max_length=10)


class SearchArgs(BaseModel):
    model_config = {"extra": "forbid"}
    query: str = Field(min_length=3, max_length=200)
    service: str | None = Field(default=None, max_length=60)
    k: int = Field(default=3, ge=1, le=5)


class WebSearchArgs(BaseModel):
    model_config = {"extra": "forbid"}
    query: str = Field(min_length=2, max_length=120)
    service: str | None = Field(default=None, max_length=60)


class ShortlistArgs(BaseModel):
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=1, max_length=60)
    action: Literal["add", "remove"] = "add"


class DraftArgs(BaseModel):
    """No confirmation field: only the app can confirm (the model cannot claim the user agreed)."""
    model_config = {"extra": "forbid"}
    name: str = Field(min_length=1, max_length=60)


class EvaluateArgs(BaseModel):
    model_config = {"extra": "forbid"}
    cancel: list[str] = Field(max_length=40)


class ScenarioProposal(BaseModel):
    model_config = {"extra": "forbid"}
    title: str = Field(min_length=3, max_length=60)
    cancel: list[str]
    keep: list[str]
    reason: str = Field(min_length=10, max_length=600, description="Why this reaches the goal; numbers only from tools")
    why: dict[str, str] = Field(default_factory=dict,
                                description="For EVERY cancelled service: one short sentence why it goes")


class FinishArgs(BaseModel):
    model_config = {"extra": "forbid"}
    scenarios: list[ScenarioProposal] = Field(min_length=1, max_length=3)


ARGS: dict[str, type[BaseModel]] = {
    "list_subscriptions": NoArgs, "group_services": NoArgs, "compare_value": CompareValueArgs,
    "search_terms": SearchArgs, "web_search": WebSearchArgs, "evaluate_scenario": EvaluateArgs,
    "shortlist": ShortlistArgs, "draft_cancellation": DraftArgs,
    "ask_user": AskUserArgs, "finish": FinishArgs,
}
SPECS = {
    "list_subscriptions": "The user's subscriptions: monthly PLN price, plan, contract, categories, usage, protected ones.",
    "group_services": "Which subscriptions replace each other (same need). Judged by the fast pipeline model.",
    "compare_value": "Compare subscriptions: PLN per active day (lower = better value), cheaper plans, what the "
                     "platform offers. Use it instead of your own knowledge.",
    "search_terms": "RAG search in the terms of service, catalog entries and the user's records (cite ids).",
    "web_search": "Look something up in allowed sources only (Wikipedia, the service's own site).",
    "evaluate_scenario": "Check a cancel list: savings, what stays, violated rules, remaining overlaps. "
                         "Every scenario you propose must pass it first.",
    "shortlist": "Reversible: add/remove a subscription on the list of cancellation candidates "
                 "(statuses added, removed, already_exists, not_found).",
    "draft_cancellation": "SENSITIVE: prepare a cancellation reminder for one subscription - only when the user's "
                          "goal asks for help with cancelling. The app asks the user to confirm; nothing is cancelled.",
    "ask_user": "Only if the goal is not specific enough: define 1-8 variables (key, question, help); the user "
                "answers each on the fixed scale not necessarily / rather not / neutral / rather yes / mostly. Once.",
    "finish": "End with 1-3 scenarios - you choose how many (title, cancel, keep, reason, why per cancelled "
              "service). Each must differ clearly in what is cancelled, cover every subscription and have passed "
              "evaluate_scenario. The answer is then reviewed against the goal; fix what the review says.",
}


class Observation(BaseModel):
    id: str
    tool: str
    ok: bool
    content: Any = None
    error: str | None = None


History = list[tuple[PlanDecision, Observation]]


@dataclass
class AgentRun:
    status: Literal["finished", "fallback"]
    variants: list[Variant]
    steps: int
    backend: str
    answers: dict[str, dict] = field(default_factory=dict)
    log: list[str] = field(default_factory=list)
    note: str = ""
    usage: dict = field(default_factory=dict)  # provider, tokens, model time, cost, wall time


class AgentUI(Protocol):
    async def ask_variables(self, variables: list[Variable]) -> dict[str, float]: ...

    def step(self, number: int, decision: PlanDecision) -> None: ...

    def observed(self, number: int, decision: PlanDecision, observation: Observation, summary: str) -> None: ...

    async def confirm_action(self, text: str) -> bool: ...


# ---------------- helpers ----------------
def _last(history: History, tool: str) -> Observation | None:
    for decision, observation in reversed(history):
        if decision.tool == tool and observation.ok:
            return observation
    return None


def _canonical(names: list[str], known: list[str]) -> tuple[list[str], list[str]]:
    out, unknown = [], []
    folded = {fold(k): k for k in known}
    for name in names:
        hit = folded.get(fold(name).strip())
        if hit is None:
            close = [k for k in known if fold(name).strip() and fold(name).strip() in fold(k)]
            hit = close[0] if len(close) == 1 else None
        if hit is None:
            unknown.append(name)
        elif hit not in out:
            out.append(hit)
    return out, unknown


def evaluations(history: History) -> dict[frozenset, dict]:
    found = {}
    for decision, observation in history:
        if decision.tool == "evaluate_scenario" and observation.ok:
            found[frozenset(observation.content["cancel"])] = observation.content
    return found


def jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def validate_finish(args: FinishArgs, known: list[str], history: History, goal: str,
                    max_similarity: float = 0.75) -> tuple[list[str], list[tuple]]:
    """Python's acceptance of the agent's answer. Returns (problems, [(proposal, cancel, keep, evaluation)])."""
    problems, accepted, seen = [], [], {}
    evaluated = evaluations(history)
    observed = json.dumps([o.content for _, o in history], default=str) + " " + goal
    for number, proposal in enumerate(args.scenarios, start=1):
        label = f"Scenario {number} ({proposal.title})"
        cancel, unknown_c = _canonical(proposal.cancel, known)
        keep, unknown_k = _canonical(proposal.keep, known)
        if unknown_c or unknown_k:
            problems.append(f"{label}: not the user's subscriptions: {unknown_c + unknown_k}. Use names from "
                            f"list_subscriptions: {known}.")
            continue
        both = set(cancel) & set(keep)
        missing = [n for n in known if n not in cancel and n not in keep]
        if both:
            problems.append(f"{label}: {sorted(both)} are in both cancel and keep.")
        if missing:
            problems.append(f"{label}: every subscription must be in cancel or keep - missing {missing}.")
        if not cancel:
            problems.append(f"{label}: a suggestion must cancel at least one subscription.")
        key = frozenset(cancel)
        if key in seen:
            problems.append(f"{label}: cancels exactly the same services as scenario {seen[key]} - scenarios must "
                            "differ in what is cancelled, not only in the description.")
        else:
            for other, other_number in seen.items():
                if jaccard(key, other) >= max_similarity:
                    problems.append(f"{label}: too similar to scenario {other_number} (they share "
                                    f"{len(key & other)} of {len(key | other)} cancelled services) - make the "
                                    "alternatives clearly different or give fewer scenarios.")
        seen.setdefault(key, number)
        why, unknown_w = {}, []
        for raw, text in proposal.why.items():
            hit, miss = _canonical([raw], known)
            if miss or hit[0] not in cancel:
                unknown_w.append(raw)
            else:
                why[hit[0]] = text.strip()
        if unknown_w:
            problems.append(f"{label}: 'why' may only explain cancelled services, not {unknown_w}.")
        missing_why = [n for n in cancel if len(why.get(n, "")) < 5]
        if missing_why:
            problems.append(f"{label}: give a short 'why' for every cancelled service - missing {missing_why}.")
        evaluation = evaluated.get(key)
        if evaluation is None:
            problems.append(f"{label}: call evaluate_scenario with cancel={sorted(cancel)} first.")
        elif not evaluation["ok"]:
            problems.append(f"{label}: evaluate_scenario reported violations: {evaluation['violations']}.")
        extra = numbers_in(proposal.reason + " " + " ".join(proposal.why.values())) - numbers_in(observed)
        if extra:
            problems.append(f"{label}: numbers not found in any tool result: {sorted(format(n, 'f') for n in extra)}.")
        if not problems or all(not p.startswith(label) for p in problems):
            accepted.append((proposal.model_copy(update={"why": why}), cancel, keep, evaluation))
    return problems, accepted


def build_variants(accepted: list[tuple], session: SessionData, history: History, source: str,
                   review_notes: list[str] | None = None) -> list[Variant]:
    from agent.app_tools import pln_monthly

    compare: dict[str, dict] = {}
    for decision, observation in history:
        if decision.tool == "compare_value" and observation.ok:
            compare |= {row["name"]: row for row in observation.content["services"]}
    variants = []
    for number, (proposal, cancel, keep, evaluation) in enumerate(accepted, start=1):
        decisions = []
        for sub in session.subscriptions:
            row = compare.get(sub.name, {})
            facts = []
            if row.get("cost_per_active_day_pln"):
                facts.append(f"{row['cost_per_active_day_pln']} PLN per active day")
            if sub.usage and sub.usage.active_days_90 is not None:
                facts.append(f"used {sub.usage.active_days_90} days in the last 90")
            elif sub.usage is None or sub.usage.days_since_last_use is None:
                facts.append("no usage data")
            if row.get("offer", {}).get("cheaper_plans"):
                cheapest = row["offer"]["cheaper_plans"][0]
                facts.append(f"cheaper plan: {cheapest['plan']} ({cheapest['monthly_price_pln']} PLN)")
            text = ("; ".join(facts)[:1].upper() + "; ".join(facts)[1:] + ".") if facts else ""
            if sub.name in proposal.why:
                text = proposal.why[sub.name].rstrip(".") + "." + (f" ({text.rstrip('.')})" if text else "")
            decisions.append(Decision(name=sub.name, action="cancel" if sub.name in cancel else "keep",
                                      reason=text, monthly_price=pln_monthly(sub)))
        notes = list(evaluation.get("warnings", []))
        notes += [f"Still overlapping ({o['need']}): {', '.join(o['still_kept'])}." for o in evaluation["overlaps_left"]]
        selection = Selection(strategy=f"scenario-{number}", title=proposal.title, cancel=cancel, keep=keep,
                              monthly_savings=Decimal(evaluation["monthly_savings_pln"]),
                              yearly_savings=Decimal(evaluation["yearly_savings_pln"]),
                              decisions=decisions, notes=notes)
        own_notes = [n.split(": ", 1)[1] for n in review_notes or [] if n.startswith(proposal.title + ":")]
        selection.notes += [f"Review: {n}" for n in own_notes]
        variants.append(Variant(selection=selection, explanation=proposal.reason, explanation_source=source,
                                verification=Verification(ok=not own_notes, issues=own_notes, checks=[
                                    "covers every subscription", "clearly differs from the other scenarios",
                                    "passed evaluate_scenario (savings and rules computed by Python)",
                                    "numbers grounded in tool results", "every cancellation justified",
                                    "reviewed against the goal" + ("" if not own_notes else " - with notes")])))
    return variants


# ---------------- policies ----------------
class RulePolicy:
    """Deterministic agent without a model - the same tools, fixed reasoning:
    list -> ask (indicators the data supports) -> group -> compare -> up to 3 candidate scenarios -> evaluate -> finish."""

    name = "offline-rules"

    def __init__(self, session: SessionData):
        self.session = session

    def _questions(self) -> list[dict]:
        from tools.scripts.preference_questions import INDICATORS, PRIORITY

        subs = self.session.subscriptions
        has_usage = any(s.usage and s.usage.active_days_90 is not None for s in subs)
        keys = [k for k in PRIORITY if k != "penalty" and (k != "usage" or has_usage)][:4]
        return [{"key": k, "question": INDICATORS[k][0], "help": INDICATORS[k][1]} for k in keys]

    def _candidates(self, history: History) -> list[tuple[str, list[str]]]:
        rows = {r["name"]: r for r in _last(history, "list_subscriptions").content["subscriptions"]}
        compared, grouped = _last(history, "compare_value"), _last(history, "group_services")
        compare = {r["name"]: r for r in compared.content["services"]} if compared else {}
        groups = grouped.content["groups"] if grouped else []  # a failed tool: decide without it
        answers = {k: v["value"] for k, v in (_last(history, "ask_user").content or {}).get("answers", {}).items()} \
            if _last(history, "ask_user") else {}
        avoid = self.session.constraints.avoid_penalties

        def eligible(name: str) -> bool:
            row = rows[name]
            return not row["protected"] and not (avoid and row["contract"] == "annual_with_penalty")

        def coef(name: str) -> Decimal:
            value = compare.get(name, {}).get("cost_per_active_day_pln")
            return Decimal(value) if value else Decimal(0)

        unused = [n for n, r in rows.items() if eligible(n) and r["active_days_90"] is not None
                  and (r["active_days_90"] <= 3 or (r["days_since_last_use"] or 0) >= 60)]
        if not unused:
            worst = sorted([n for n in rows if eligible(n) and coef(n) > 0], key=coef, reverse=True)
            unused = worst[:1] or [n for n in rows if eligible(n)][:1]
        dedupe = list(unused)
        if answers.get("duplicates", 0) > -0.5:
            for group in groups:
                members = [m for m in group["members"] if m in rows]
                best = min(members, key=lambda m: (coef(m) or Decimal(10 ** 6)))
                dedupe += [m for m in members if m != best and eligible(m) and m not in dedupe]
        bold = list(dedupe)
        if answers.get("aggressiveness", 0) > -0.5:
            bold += [n for n, r in rows.items() if eligible(n) and n not in bold and r["active_days_90"] is not None
                     and r["active_days_90"] <= 10]
        out, seen = [], set()
        for title, cancel in (("Drop what you don't use", unused), ("One service per need", dedupe),
                              ("Bolder clean-up", bold)):
            if cancel and frozenset(cancel) not in seen:
                seen.add(frozenset(cancel))
                out.append((title, cancel))
        return out

    def decide(self, goal: str, history: History, steps_left: int) -> tuple[PlanDecision, dict]:
        if _last(history, "list_subscriptions") is None:
            return PlanDecision(thought="Start from the user's actual subscriptions.", tool="list_subscriptions"), {}
        if not any(d.tool == "ask_user" for d, _ in history):
            return PlanDecision(thought="The goal leaves the weights open - ask what matters.", tool="ask_user",
                                args={"questions": self._questions()}), {}
        failed = {d.tool for d, o in history if not o.ok}
        if _last(history, "group_services") is None and "group_services" not in failed:
            return PlanDecision(thought="Find services that replace each other.", tool="group_services"), {}
        if _last(history, "compare_value") is None and "compare_value" not in failed:
            names = [r["name"] for r in _last(history, "list_subscriptions").content["subscriptions"]][:10]
            return PlanDecision(thought="Compare cost against use for every service.", tool="compare_value",
                                args={"names": names}), {}
        compared = _last(history, "compare_value")
        worst = compared.content.get("highest_coefficient") if compared else None
        if worst and not any(d.tool == "shortlist" for d, _ in history):
            return PlanDecision(thought=f"{worst} gives the least per active day - mark it as a candidate.",
                                tool="shortlist", args={"name": worst, "action": "add"}), {}
        candidates = self._candidates(history)
        done = evaluations(history)
        for title, cancel in candidates:
            if not any(frozenset(e["cancel"]) == frozenset(cancel) for e in done.values()):
                return PlanDecision(thought=f"Check the scenario '{title}'.", tool="evaluate_scenario",
                                    args={"cancel": cancel}), {}
        rows = [r["name"] for r in _last(history, "list_subscriptions").content["subscriptions"]]
        scenarios = []
        for title, cancel in candidates:
            evaluation = done[frozenset(cancel)]
            if not evaluation["ok"]:
                continue
            reason = (f"Cancels {', '.join(evaluation['cancel'])} and saves {evaluation['monthly_savings_pln']} PLN "
                      f"per month ({evaluation['yearly_savings_pln']} PLN per year).")
            why = {}
            for name in evaluation["cancel"]:
                row = next(r for r in _last(history, "list_subscriptions").content["subscriptions"] if r["name"] == name)
                if row["active_days_90"] is not None and row["active_days_90"] <= 10:
                    why[name] = f"Rarely used: only {row['active_days_90']} active days in the last three months."
                else:
                    why[name] = "Another service covers the same need with better value."
            scenarios.append({"title": title, "cancel": evaluation["cancel"],
                              "keep": [n for n in rows if n not in evaluation["cancel"]], "reason": reason, "why": why})
        return PlanDecision(thought="The checked scenarios reach the goal.", tool="finish",
                            args={"scenarios": scenarios[:3]}), {}


class AgentLLMPolicy:
    """The AGENT model plans each step as Decision JSON (schema-constrained); falls back to the rules per step."""

    def __init__(self, client, session: SessionData, fallback: RulePolicy, previous: list[dict] | None = None):
        self.client = client
        self.session = session
        self.fallback = fallback
        self.previous = previous or []
        self.name = f"ollama:{client.agent_model}"

    def _payload(self, goal: str, history: History, steps_left: int) -> dict:
        def compact(observation: Observation, full: bool) -> Any:
            text = json.dumps(observation.content, ensure_ascii=False, default=str)
            limit = 2500 if full else 400
            return text if len(text) <= limit else text[:limit] + "…(cut)"

        recent = len(history) - 6
        return {
            "goal": goal,
            "constraints": self.session.constraints.model_dump(),
            "subscriptions": [s.name for s in self.session.subscriptions],
            "steps_left": steps_left,
            "asked_user_already": any(d.tool == "ask_user" and o.ok for d, o in history),
            "max_questions": MAX_QUESTIONS,
            "previous_runs": self.previous,
            "tools": {name: {"description": SPECS[name], "args": ARGS[name].model_json_schema()} for name in SPECS},
            "history": [{"decision": d.model_dump(), "observation": {
                "id": o.id, "ok": o.ok, "error": o.error, "content": compact(o, i >= recent)}}
                for i, (d, o) in enumerate(history)],
        }

    def decide(self, goal: str, history: History, steps_left: int) -> tuple[PlanDecision, dict]:
        from agent.llm import chat_json, prompt, usage_mark, usage_since
        from llm.client import LLMError

        mark = usage_mark(self.client)
        try:
            decision, raws, errors = chat_json(self.client, prompt("app_agent"), self._payload(goal, history, steps_left),
                                               PlanDecision, task="app_agent", model=self.client.agent_model,
                                               max_tokens=1200)
            return decision, {"raw": raws[-1], "schema_errors": errors, "usage": usage_since(self.client, mark)}
        except LLMError as error:
            decision, _ = self.fallback.decide(goal, history, steps_left)
            return decision, {"fallback": self.fallback.name, "llm_error": str(error),
                              "usage": usage_since(self.client, mark)}


# ---------------- the loop ----------------
def summarize(decision: PlanDecision, observation: Observation) -> str:
    """One line for the panel: what came back."""
    if not observation.ok:
        return (observation.error or "failed")[:260]
    c = observation.content or {}
    tool = decision.tool
    if tool == "list_subscriptions":
        return f"{len(c['subscriptions'])} subscriptions, {c['total_monthly_pln']} PLN per month"
    if tool == "group_services":
        groups = "; ".join(f"{g['need']}: {', '.join(g['members'])}" for g in c["groups"]) or "nothing overlaps"
        return f"{groups} ({'pipeline model' if c['source'] == 'pipeline-model' else 'catalog categories'})"
    if tool == "compare_value":
        return (f"best value: {c['lowest_coefficient'] or '-'}, weakest: {c['highest_coefficient'] or '-'} "
                f"(PLN per active day)")
    if tool == "search_terms":
        return f"{len(c['hits'])} fragments: " + ", ".join(h["id"] for h in c["hits"]) + (f" - {c['note']}" if c["note"] else "")
    if tool == "web_search":
        return "sources: " + ", ".join(r["source"] for r in c["results"])
    if tool == "evaluate_scenario":
        text = f"cancel {', '.join(c['cancel']) or 'nothing'} -> saves {c['monthly_savings_pln']} PLN per month"
        return text + (f"; violations: {' '.join(c['violations'])}" if c["violations"] else "")
    if tool == "ask_user":
        return ", ".join(f"{a['question']} {a['label']}" for a in c["answers"].values())
    if tool == "finish":
        return f"accepted {c['accepted']} scenario(s)"
    if tool in ("shortlist", "draft_cancellation"):
        extra = f" (shortlist: {', '.join(c['shortlist']) or 'empty'})" if "shortlist" in c else ""
        return f"{c.get('status')}: {c.get('name', '')}{extra}" + (f" - {c['reason']}" if c.get("reason") else "")
    return ""


async def run(session: SessionData, toolbox, policy, ui: AgentUI, *, max_steps: int = 12,
              tracer: Tracer | None = None, max_similarity: float = 0.75, review_rounds: int = 2,
              session_folder=None) -> AgentRun:
    """session_folder: where the app records the user's confirmations for sensitive tools."""
    from pathlib import Path

    session_folder = Path(session_folder or getattr(toolbox, "folder", ".") or ".")
    tracer = tracer or Tracer("app", enabled=False)
    goal = session.goal
    known = [s.name for s in session.subscriptions]
    history: History = []
    answers: dict[str, dict] = {}
    log: list[str] = []
    rules = policy if isinstance(policy, RulePolicy) else RulePolicy(session)
    current, note = policy, ""
    reviews, best = 0, None
    can_review = "review_scenarios" in (getattr(toolbox, "tools", None) or getattr(toolbox, "TOOLS", ()))
    tracer.event("run_start", goal=goal, policy=policy.name, toolbox=toolbox.name, max_steps=max_steps)

    def done(variants: list[Variant], step: int, review_notes: list[str] | None = None) -> AgentRun:
        tracer.event("run_end", status="finished", steps=step, scenarios=[v.selection.title for v in variants],
                     review_notes=review_notes or [])
        return AgentRun("finished" if current is policy else "fallback", variants, step, policy.name, answers,
                        log, note, {**tracer.totals, "wall_ms": round((time.perf_counter() - run_started) * 1000, 1)})

    run_started = time.perf_counter()
    step, limit = 0, max_steps
    while step < limit:
        step += 1
        started = time.perf_counter()
        decision, meta = await asyncio.to_thread(current.decide, goal, history, limit - step + 1)
        if "usage" not in meta:
            from agent.llm import OFFLINE_USAGE

            meta["usage"] = dict(OFFLINE_USAGE)
        obs_id = f"obs-{step}"
        tracer.event("decision", step=step, tool=decision.tool, args=decision.args, thought=decision.thought,
                     decide_ms=round((time.perf_counter() - started) * 1000, 1), **meta)
        ui.step(step, decision)
        log.append(f"{step}. {decision.tool} - {decision.thought}")

        def observe(ok: bool, content: Any = None, error: str | None = None) -> None:
            observation = Observation(id=obs_id, tool=decision.tool, ok=ok, content=content, error=error)
            history.append((decision, observation))
            tracer.event("observation", step=step, id=obs_id, tool=decision.tool, ok=ok, error=error, content=content)
            summary = summarize(decision, observation)
            ui.observed(step, decision, observation, summary)
            log.append(f"   {'-> ' + summary if ok else 'rejected: ' + summary}")

        try:
            args = ARGS[decision.tool].model_validate(decision.args)
        except ValidationError as error:
            observe(False, error=f"Invalid arguments: {error.errors(include_url=False)}")
            continue

        if decision.tool == "ask_user":
            if any(d.tool == "ask_user" for d, o in history if o.ok):
                observe(False, error="You already asked the user once - use the answers you have.")
                continue
            keys = [v.key for v in args.questions]
            if len(set(keys)) != len(keys):
                observe(False, error="Variable keys must be unique.")
                continue
            values = await ui.ask_variables(args.questions)
            answers = {v.key: {"question": v.question, "value": values.get(v.key, 0.0),
                               "label": LEVELS[round((values.get(v.key, 0.0) + 1) * 2)]} for v in args.questions}
            observe(True, {"answers": answers, "scale": LEVELS})
            continue

        if decision.tool == "finish":
            problems, accepted = validate_finish(args, known, history, goal, max_similarity)
            if problems:
                observe(False, error="The answer was rejected by Python: " + " ".join(problems))
                continue
            source = "template" if current is rules else "llm"
            review = {"ok": True, "problems": []}
            if can_review:
                try:
                    review = await asyncio.to_thread(toolbox.call, "review_scenarios", {
                        "scenarios": [{"title": p.title, "cancel": c, "reason": p.reason} for p, c, _, _ in accepted],
                        "answers": {a["question"]: a["label"] for a in answers.values()}})
                except Exception as error:  # noqa: BLE001 - no review is not a reason to lose the answer
                    tracer.event("review_failed", error=str(error))
            variants = build_variants(accepted, session, history, source,
                                      review["problems"] if reviews >= review_rounds else None)
            best = (variants, review["problems"])
            if review["problems"] and reviews < review_rounds and current is not rules:
                reviews += 1
                observe(False, error=f"Review {reviews}/{review_rounds} ({review.get('source', 'rules')}): the answer "
                                     "passed Python's checks, but: " + " ".join(review["problems"]) +
                                     " Revise the scenarios and finish again.")
                limit = max(limit, step + 4)
                continue
            problems = review["problems"]
            if problems:
                # no more fixes: drop the scenarios that failed the review when at least one passed it
                failed = {p.split(":", 1)[0] for p in problems}
                passing = [a for a in accepted if a[0].title not in failed]
                if passing:
                    log.append(f"   dropped after review: {', '.join(sorted(failed))}")
                    note = f"Dropped after the review (did not reach the goal): {', '.join(sorted(failed))}."
                    accepted, problems = passing, []
            variants = build_variants(accepted, session, history, source, problems)
            observe(True, {"accepted": len(variants), "review": review})
            return done(variants, step, problems)

        if decision.tool in SENSITIVE:
            # the server refuses without the app's token; the APP asks the user - the model's word is not enough
            try:
                first = await asyncio.to_thread(toolbox.call, decision.tool, args.model_dump())
                if first.get("status") == "confirmation_required":
                    allowed = await ui.confirm_action(
                        f"The agent wants to prepare a cancellation reminder for {first['name']} (nothing will be "
                        "cancelled or sent). Allow?")
                    if allowed:
                        import secrets

                        token = secrets.token_hex(8)
                        file = session_folder / "confirmations.json"
                        tokens = json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}
                        tokens[first["name"]] = token
                        file.write_text(json.dumps(tokens), encoding="utf-8")
                        content = await asyncio.to_thread(toolbox.call, decision.tool,
                                                          {**args.model_dump(), "confirmation": token})
                    else:
                        content = {"status": "declined_by_user", "name": first["name"],
                                   "message": "The user did not allow it - do not try again."}
                    observe(True, {"confirmation": "required", **content})
                else:
                    observe(True, first)
            except Exception as error:  # noqa: BLE001
                observe(False, error=f"{type(error).__name__}: {str(error)[:300]}")
            continue

        try:
            content = await asyncio.to_thread(toolbox.call, decision.tool, args.model_dump(exclude_none=True))
            observe(True, content)
        except Exception as error:  # noqa: BLE001 - a failing tool is an observation, not a crash
            observe(False, error=f"{type(error).__name__}: {str(error)[:300]}")

        if step == limit and current is not rules:
            if best is not None:  # an accepted answer exists - keep it with the review notes
                note = "The agent ran out of steps while revising - showing its last accepted answer with the notes."
                return done(best[0], step, best[1])
            current, limit = rules, limit + 10
            note = (f"The agent model did not finish within {max_steps} steps - the remaining steps were completed "
                    "by the rule policy.")
            log.append(note)
    if best is not None:
        return done(best[0], step, best[1])
    raise RuntimeError("The agent could not produce a valid answer.")
