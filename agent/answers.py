"""Answer texts built only from tool results (used by the offline policy and by the graph's fact branch)."""

from __future__ import annotations


def cost(data: dict, wants_yearly: bool, single: bool) -> str:
    if single and len(data["subscriptions"]) == 1:
        row = data["subscriptions"][0]
        if wants_yearly:
            return f"You pay {row['yearly']} PLN per year for {row['name']} ({row['monthly']} PLN per month)."
        return f"You pay {row['monthly']} PLN per month for {row['name']} ({row['yearly']} PLN per year)."
    return (f"In total you pay {data['total_monthly']} PLN per month ({data['total_yearly']} PLN per year) "
            f"for {len(data['subscriptions'])} subscriptions.")


def overlaps(data: dict) -> str:
    groups = data.get("overlaps", [])
    if not groups:
        return "None of your subscriptions overlap."
    return "These subscriptions overlap: " + "; ".join(f"{' and '.join(g['members'])} ({g['need']})" for g in groups) + "."


def usage(data: dict) -> str | None:
    if not data.get("last_used"):
        return None
    return f"You last used {data['name']} on {data['last_used']} ({data['days_since_last_use']} days ago)."


def listing(names: list[str]) -> str:
    return f"You have {len(names)} subscriptions: {', '.join(names)}."


def quote(service: str | None, sentence: str) -> str:
    return f"According to the {service} terms: \"{sentence}\"" if service else f"According to the terms: \"{sentence}\""
