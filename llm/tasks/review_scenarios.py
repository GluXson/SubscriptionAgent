"""LLM task (fast pipeline model, inside the MCP server): does each scenario of the agent reach the user's goal?

The agent's answer has already passed Python's checks (coverage, distinct scenarios, rules, grounded numbers);
this review judges the MEANING: does the change follow from the goal and the user's answers? A scenario judged
"does not reach the goal" goes back to the agent with the problem, and the agent revises its answer.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from llm.task import LLMTask


class ScenarioFacts(BaseModel):
    title: str
    cancel: list[str]
    keep: list[str]
    reason: str
    monthly_savings_pln: str
    overlaps_left: list[str] = Field(default_factory=list)


class ReviewInput(BaseModel):
    goal: str
    answers: dict[str, str] = Field(default_factory=dict)
    scenarios: list[ScenarioFacts]


class Verdict(BaseModel):
    title: str
    meets_goal: bool
    problem: str = Field(default="", max_length=240)


class ReviewOutput(BaseModel):
    scenarios: list[Verdict]


class ReviewScenarios(LLMTask[ReviewInput, ReviewOutput]):
    name = "review_scenarios"
    prompt = "review_scenarios"
    output_model = ReviewOutput
    max_tokens = 700

    def validate(self, inp: ReviewInput, out: ReviewOutput) -> list[str]:
        problems = []
        if sorted(v.title for v in out.scenarios) != sorted(s.title for s in inp.scenarios):
            problems.append("Give exactly one verdict for every scenario, with the same title.")
        for verdict in out.scenarios:
            if not verdict.meets_goal and len(verdict.problem.strip()) < 10:
                problems.append(f"{verdict.title}: say concretely what does not match the goal.")
        return problems
