"""Dwa kafelki z gotowym celem pod pytaniem "Co chcesz osiagnac?" - bez kwot.

1. Python zbiera obserwacje (hints) z danych:
   - overlap  - uslugi, ktore sie dubluja (ocena modelu, np. kilka serwisow z serialami),
   - unused   - uslugi nieuzywane od 60+ dni (tylko gdy sa dane o uzywaniu),
   - value    - uslugi, ktore wedlug modelu daja malo za swoja cene,
   - tidy     - zawsze: rozsadne porzadki bez rewolucji,
   - bold     - zawsze: smiale ciecie.
2. Model (suggest_goals) nazywa dwie z nich i formuluje cel; walidacja pilnuje, zeby nie bylo kwot.
3. Bez modelu albo po nieudanej walidacji - kafelki z szablonu.
Klikniety kafelek trafia do parse_preferences jak zwykla odpowiedz i ustawia poczatkowe suwaki.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from core.models import Subscription
from llm.tasks.suggest_goals import GoalsInput, GoalTile, SuggestGoals

NAME = "goal_suggestions"
LABEL = "Propozycje celu"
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
                          description="Usługi, które się dublują: " + "; ".join(
                              f"{g.need} ({', '.join(g.members)})" for g in overlaps.groups) + "."))
    unused = [s.name for s in subs if not s.keep and s.usage and s.usage.days_since_last_use is not None
              and s.usage.days_since_last_use >= UNUSED_DAYS]
    if unused:
        hints.append(Hint(kind="unused", services=unused, description="Usługi nieużywane od ponad dwóch miesięcy."))
    weak = [name for name, value in overlaps.value.items() if value <= 2
            and not next((s.keep for s in subs if s.name == name), False)]
    if weak:
        hints.append(Hint(kind="value", services=weak, description="Usługi, które dają mało za swoją cenę."))
    hints.append(Hint(kind="tidy", description="Rozsądne porządki – tylko to, co oczywiste."))
    hints.append(Hint(kind="bold", description="Śmiałe cięcie – zostaje tylko to, co naprawdę się opłaca."))
    return hints


def template_tile(hint: Hint) -> GoalTile:
    if hint.kind == "overlap":
        if len(hint.needs) == 1:
            return GoalTile(title=f"Jedna platforma: {hint.needs[0]}",
                            goal=f"Chcę zostawić jedną platformę ({hint.needs[0]}) – tę, która daje najwięcej "
                                 "za swoją cenę.")
        return GoalTile(title="Bez dublujących się usług",
                        goal=f"Chcę zostawić po jednej z usług, które się dublują ({', '.join(hint.needs)}) – "
                             "tę, która daje najwięcej za swoją cenę.")
    if hint.kind == "unused":
        return GoalTile(title="Bez nieużywanych usług",
                        goal="Chcę zrezygnować z usług, z których nie korzystam.")
    if hint.kind == "value":
        return GoalTile(title="Tylko to, co się opłaca",
                        goal="Chcę zostawić tylko usługi, które dają dużo za swoją cenę.")
    if hint.kind == "bold":
        return GoalTile(title="Tnij śmiało", goal="Tnij śmiało – zostaw tylko to, co naprawdę się opłaca.")
    return GoalTile(title="Porządki bez rewolucji",
                    goal="Chcę uporządkować subskrypcje ostrożnie – jak najmniej zmian, tylko to, co oczywiste.")


def facts_for(subs: list[Subscription], hints: list[Hint]) -> dict:
    from tools.scripts.service_overlaps import find

    overlaps = find(subs)
    return {
        "subscriptions": [{"name": s.name, "co_daje": overlaps.does.get(s.name, ""), "zostaw": s.keep} for s in subs],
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
