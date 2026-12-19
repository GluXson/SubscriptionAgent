"""Meeting 1 - a bounded agent loop: the model chooses the next tool, and each tool result shapes the next step.

    question -> [policy.decide -> validate -> guard -> execute -> observation] x at most max_steps -> answer | refuse

Bounds and guards (all enforced by Python, not by the prompt):
- at most `max_steps` decisions; when the budget runs out the run ends as `budget_exhausted` (no answer is invented),
- every Decision.args is validated against the tool's Pydantic model; an invalid call is not executed - the
  validation error becomes the observation, so the model can correct itself in the next step,
- an identical repeated call is not executed again (the earlier observation id is returned instead),
- `answer` is accepted only when its citations exist and every number in it appears in the observations;
  otherwise the rejection becomes an observation and the loop continues,
- the toolbox is read-only (no tool can cancel, pay or write anything).
"""

from __future__ import annotations

import json
import time

from pydantic import ValidationError

from agent.policy import History, Policy, PolicyError
from agent.schemas import TOOL_ARGS, AgentResult, Decision, Observation
from agent.toolbox import Toolbox
from agent.tracing import Tracer
from core.textutil import numbers_in

MAX_STEPS = 6


def _evidence_ids(history: History) -> set[str]:
    ids = set()
    for _, observation in history:
        ids.add(observation.id)
        if observation.ok and isinstance(observation.content, dict):
            ids |= {hit["id"] for hit in observation.content.get("hits", [])}
    return ids


def check_answer(text: str, citations: list[str], question: str, history: History) -> list[str]:
    """Grounding check: citations must exist, numbers must come from observations (or the question)."""
    problems = []
    known = _evidence_ids(history)
    if not citations:
        problems.append("The answer has no citations - cite the observation ids or chunk ids you used.")
    unknown = [c for c in citations if c not in known]
    if unknown:
        problems.append(f"Unknown citations: {unknown}. Valid ids: {sorted(known)}.")
    seen = json.dumps([o.content for _, o in history], default=str) + " " + question
    extra = numbers_in(text) - numbers_in(seen)
    if extra:
        problems.append(f"Numbers not found in any observation: {sorted(format(n, 'f') for n in extra)}.")
    return problems


def run(question: str, toolbox: Toolbox, policy: Policy, *, max_steps: int = MAX_STEPS,
        tracer: Tracer | None = None) -> AgentResult:
    tracer = tracer or Tracer("loop")
    tracer.event("run_start", question=question, policy=policy.name, toolbox=toolbox.name, max_steps=max_steps)
    history: History = []
    calls: dict[str, str] = {}

    for step in range(1, max_steps + 1):
        started = time.perf_counter()
        try:
            decision, meta = policy.decide(question, history, max_steps - step + 1)
            if "usage" not in meta:
                from agent.llm import OFFLINE_USAGE

                meta["usage"] = dict(OFFLINE_USAGE)
        except PolicyError as error:
            tracer.event("policy_error", step=step, error=str(error))
            break
        obs_id = f"obs-{step}"
        tracer.event("decision", step=step, tool=decision.tool, args=decision.args, thought=decision.thought,
                     decide_ms=round((time.perf_counter() - started) * 1000, 1), **meta)

        try:
            args = TOOL_ARGS[decision.tool].model_validate(decision.args).model_dump()
        except ValidationError as error:
            observation = Observation(id=obs_id, tool=decision.tool, ok=False, content=None,
                                      error=f"Invalid arguments: {error.errors(include_url=False)}")
            history.append((decision, observation))
            tracer.event("validation_error", step=step, tool=decision.tool, error=observation.error)
            continue

        if decision.tool == "refuse":
            result = AgentResult(question=question, status="refused", answer=args["reason"], steps=step,
                                 tools_used=[d.tool for d, _ in history] + ["refuse"], backend=policy.name,
                                 run_id=tracer.run_id)
            tracer.event("run_end", **result.model_dump())
            return result

        if decision.tool == "answer":
            problems = check_answer(args["text"], args["citations"], question, history)
            if not problems:
                result = AgentResult(question=question, status="answered", answer=args["text"],
                                     citations=args["citations"], steps=step,
                                     tools_used=[d.tool for d, _ in history] + ["answer"], backend=policy.name,
                                     run_id=tracer.run_id)
                tracer.event("run_end", **result.model_dump())
                return result
            observation = Observation(id=obs_id, tool="answer", ok=False, content=None,
                                      error="Answer rejected by the grounding check: " + " ".join(problems))
            history.append((decision, observation))
            tracer.event("answer_rejected", step=step, problems=problems)
            continue

        key = json.dumps([decision.tool, args], sort_keys=True, default=str)
        if key in calls:
            observation = Observation(id=obs_id, tool=decision.tool, ok=False, content=None,
                                      error=f"Duplicate call - the result is already in {calls[key]}. Use it or try "
                                            f"something else.")
            history.append((decision, observation))
            tracer.event("duplicate_call", step=step, tool=decision.tool, previous=calls[key])
            continue

        tool_started = time.perf_counter()
        try:
            content = toolbox.call(decision.tool, args)
            observation = Observation(id=obs_id, tool=decision.tool, ok=True, content=content)
            calls[key] = obs_id
        except Exception as error:  # noqa: BLE001 - a failing tool is an observation, not a crash
            observation = Observation(id=obs_id, tool=decision.tool, ok=False, content=None,
                                      error=f"{type(error).__name__}: {error}")
        history.append((decision, observation))
        tracer.event("observation", step=step, id=obs_id, tool=decision.tool, ok=observation.ok,
                     error=observation.error, content=observation.content,
                     tool_ms=round((time.perf_counter() - tool_started) * 1000, 1))

    result = AgentResult(question=question, status="budget_exhausted",
                         answer="I could not finish within the step budget, so I give no answer.",
                         steps=len(history), tools_used=[d.tool for d, _ in history], backend=policy.name,
                         run_id=tracer.run_id)
    tracer.event("run_end", **result.model_dump())
    return result


def make_policy(client) -> Policy:
    from agent.policy import LLMPolicy, RulePolicy

    return LLMPolicy(client, fallback=RulePolicy()) if client is not None else RulePolicy()


def answer_question(question: str, toolbox: Toolbox, client=None, **kwargs) -> AgentResult:
    """Convenience entry used by the app and the CLI."""
    return run(question, toolbox, make_policy(client), **kwargs)


__all__ = ["run", "answer_question", "check_answer", "MAX_STEPS", "Decision"]
