"""The agent's tools. Read-only: none of them changes data, pays or cancels anything.

LocalToolbox runs them in-process over a Case; mcp_server/server.py exposes the same functions over MCP and
agent/mcp_client.py (McpToolbox) calls them through the protocol. Both return plain JSON-able dicts.
cost_summary reuses the existing `report` tool through the tool registry (validation, hooks and logs included).
"""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from typing import Any, Protocol

from agent.case import Case
from agent.retrieval import TermsIndex
from agent.schemas import SubscriptionView
from core.textutil import fold, match_name

READ_ONLY_TOOLS = ("list_subscriptions", "get_subscription", "cost_summary", "find_overlaps", "search_terms")


class Toolbox(Protocol):
    name: str

    def call(self, tool: str, args: dict[str, Any]) -> Any: ...


class LocalToolbox:
    name = "local"

    def __init__(self, case: Case, index: TermsIndex | None = None):
        self.case = case
        self.index = index or TermsIndex(case.terms)

    # --- helpers ---
    def _find(self, name: str):
        matched = match_name(name, self.case.names())
        return next((s for s in self.case.subscriptions if s.name == matched), None) if matched else None

    def _view(self, sub) -> dict:
        used = self.case.last_used.get(sub.name)
        return SubscriptionView(
            name=sub.name, price=sub.price, currency=sub.currency, period=sub.period,
            monthly_price=sub.monthly_price, category=self.case.categories.get(sub.name, ""), plan=sub.plan,
            contract=sub.contract, last_used=used.isoformat() if used else None,
            days_since_last_use=(self.case.today - used).days if used else None,
            has_terms=sub.name in self.case.terms,
        ).model_dump(mode="json")

    # --- tools ---
    def list_subscriptions(self) -> dict:
        return {"subscriptions": [self._view(s) for s in self.case.subscriptions], "count": len(self.case.subscriptions)}

    def get_subscription(self, name: str) -> dict:
        sub = self._find(name)
        if sub is None:
            return {"found": False, "name": name, "known_names": self.case.names()}
        return {"found": True, **self._view(sub)}

    def cost_summary(self, names: list[str] | None = None) -> dict:
        from core.registry import tools

        chosen, unknown = [], []
        for name in names or []:
            sub = self._find(name)
            (chosen.append(sub) if sub else unknown.append(name))
        subs = chosen if names else list(self.case.subscriptions)
        report = tools.call("report", subscriptions=subs)
        return {
            "subscriptions": [{"name": r.name, "monthly": str(r.monthly_price), "yearly": str(r.yearly_price),
                               "currency": r.currency} for r in report.rows],
            "total_monthly": str(report.total_monthly), "total_yearly": str(report.total_yearly),
            "currency": "PLN", "unknown_names": unknown, "notes": report.notes,
        }

    def find_overlaps(self) -> dict:
        groups = defaultdict(list)
        for sub in self.case.subscriptions:
            category = self.case.categories.get(sub.name, "")
            if category:
                groups[category].append(sub.name)
        overlaps = [{"need": need, "members": members} for need, members in groups.items() if len(members) > 1]
        if not self.case.categories:
            return {"overlaps": [], "note": "No categories in the data - overlaps cannot be determined."}
        return {"overlaps": overlaps}

    def search_terms(self, query: str, service: str | None = None, k: int = 3) -> dict:
        if service:
            sub = self._find(service)
            if sub is None:
                return {"hits": [], "note": f"'{service}' is not one of the user's subscriptions."}
            if sub.name not in self.case.terms:
                return {"hits": [], "note": f"No terms of service are available for {sub.name}."}
            service = sub.name
        hits = self.index.search(query, service=service, k=k)
        return {"hits": [h.model_dump() for h in hits], "embedder": self.index.embedder.name}

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        if tool not in READ_ONLY_TOOLS:
            raise ValueError(f"Unknown tool: {tool}")
        return getattr(self, tool)(**args)


def money_str(value: Decimal | str | None) -> str:
    return "unknown" if value is None else f"{Decimal(str(value)):.2f}"


def same(a: str, b: str) -> bool:
    return fold(a) == fold(b)
