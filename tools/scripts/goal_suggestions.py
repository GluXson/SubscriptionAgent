"""Two tiles with a ready-made goal under the question "What do you want to achieve?" - no amounts.

1. Python collects observations (hints) from the data:
   - overlap  - services that overlap (model judgement, e.g. several series platforms),
   - unused   - services unused for 60+ days (only when usage data exists),
   - value    - services that, according to the model, give little for their price,
   - tidy     - always: a sensible clean-up without a revolution,
   - bold     - always: a bold cut.
2. The model (suggest_goals) names two of them and phrases the goal; validation ensures there are no amounts.
3. Without the model or after failed validation - template tiles.
A clicked tile goes to parse_preferences like a normal answer and sets the initial sliders.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from core.models import Subscription
from llm.tasks.suggest_goals import GoalsInput, GoalTile, SuggestGoals

NAME = "goal_suggestions"
LABEL = "Goal suggestions"
CRITICAL = False
USES_LLM = True

UNUSED_DAYS = 60


class Hint(BaseModel):
    kind: Literal["overlap", "unused", "value", "tidy", "bold"]
    description: str
    services: list[str] = Field(default_factory=list)
    needs: list[str] = Field(default_factory=list)


class Input(BaseModel):
    subscriptions: list[Subscription]
    limit: int = 2


class Output(BaseModel):
    tiles: list[GoalTile] = Field(default_factory=list)
    hints: list[Hint] = Field(default_factory=list)
    source: Literal["llm", "template", "none"] = "none"


def build_hints(subs: list[Subscription]) -> list[Hint]:
    from tools.scripts.service_overlaps import find

    overlaps = find(subs)
    hints: list[Hint] = []
    if overlaps.groups:
        needs = [g.need for g in overlaps.groups]
        hints.append(Hint(kind="overlap", needs=needs, services=[m for g in overlaps.groups for m in g.members],
                          description="Services that overlap: " + "; ".join(
                              f"{g.need} ({', '.join(g.members)})" for g in overlaps.groups) + "."))
    unused = [s.name for s in subs if not s.keep and s.usage and s.usage.days_since_last_use is not None
              and s.usage.days_since_last_use >= UNUSED_DAYS]
    if unused:
        hints.append(Hint(kind="unused", services=unused, description="Services unused for more than two months."))
    weak = [name for name, value in overlaps.value.items() if value <= 2
            and not next((s.keep for s in subs if s.name == name), False)]
    if weak:
        hints.append(Hint(kind="value", services=weak, description="Services that give little for their price."))
    hints.append(Hint(kind="tidy", description="Sensible clean-up - only the obvious."))
    hints.append(Hint(kind="bold", description="Bold cut - keep only what is really worth it."))
    return hints


def template_tile(hint: Hint) -> GoalTile:
    if hint.kind == "overlap":
        if len(hint.needs) == 1:
            return GoalTile(title=f"One platform: {hint.needs[0]}",
                            goal=f"I want to keep one platform ({hint.needs[0]}) - the one that gives the most "
                                 "for its price.")
        return GoalTile(title="No overlapping services",
                        goal=f"I want to keep one of each group of overlapping services ({', '.join(hint.needs)}) - "
                             "the one that gives the most for its price.")
    if hint.kind == "unused":
        return GoalTile(title="No unused services",
                        goal="I want to cancel the services I don't use.")
    if hint.kind == "value":
        return GoalTile(title="Only what is worth it",
                        goal="I want to keep only the services that give a lot for their price.")
    if hint.kind == "bold":
        return GoalTile(title="Cut boldly", goal="Cut boldly - keep only what is really worth it.")
    return GoalTile(title="Clean-up without a revolution",
                    goal="I want to tidy up my subscriptions carefully - as few changes as possible, only the obvious.")


def facts_for(subs: list[Subscription], hints: list[Hint]) -> dict:
    from tools.scripts.service_overlaps import find

    overlaps = find(subs)
    return {
        "subscriptions": [{"name": s.name, "provides": overlaps.does.get(s.name, ""), "keep": s.keep} for s in subs],
        "hints": [{"kind": h.kind, "opis": h.description, "services": h.services} for h in hints],
    }


def run(inp: Input) -> Output:
    hints = build_hints(inp.subscriptions)
    if not inp.subscriptions:
        return Output()
    specific = [h for h in hints if h.kind not in ("tidy", "bold")]
    offered = (specific + [h for h in hints if h.kind in ("tidy", "bold")])[: max(inp.limit, 4)]
    result = SuggestGoals().run(GoalsInput(facts=facts_for(inp.subscriptions, offered)))
    if result.source == "llm" and result.value:
        tiles = [GoalTile(title=t.title.strip().rstrip("."), goal=t.goal.strip()) for t in result.value.tiles]
        return Output(tiles=tiles, hints=offered, source="llm")
    return Output(tiles=[template_tile(h) for h in offered[: inp.limit]], hints=offered, source="template")
