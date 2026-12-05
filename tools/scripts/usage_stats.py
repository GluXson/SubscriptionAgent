"""Agregacja wizyt per domena: miesiace, dni aktywnosci, trend, ostatnie uzycie, strony platnosci."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, Field

from core.catalog import SUBSCRIPTION_PATH, usage_key
from core.models import DomainUsage, Visit
from core.settings import get_settings

NAME = "usage_stats"
LABEL = "Liczenie statystyk użycia"
CRITICAL = True


class Input(BaseModel):
    visits: list[Visit]
    now: datetime | None = None
    rare_max_visits: int | None = None
    billing_keywords: list[str] | None = None


class Output(BaseModel):
    domains: list[DomainUsage] = Field(default_factory=list)
    total_visits: int = 0


def _is_billing(path: str, keywords: list[str]) -> bool:
    segments = [s for s in path.strip("/").split("/") if s]
    for segment in segments:
        words = segment.replace("_", "-").split("-")
        if any(k in words or f"{k}s" in words for k in keywords):
            return True
    return False


def run(inp: Input) -> Output:
    settings = get_settings().history
    now = inp.now or datetime.now(timezone.utc)
    rare_max = inp.rare_max_visits if inp.rare_max_visits is not None else settings.rare_max_visits
    keywords = [k.lower() for k in (inp.billing_keywords or settings.billing_keywords)]

    groups: dict[str, list[Visit]] = defaultdict(list)
    key_cache: dict[str, str] = {}
    for visit in inp.visits:
        key = key_cache.get(visit.host)
        if key is None:
            key = key_cache[visit.host] = usage_key(visit.host)
        groups[key].append(visit)

    last_90 = now - timedelta(days=90)
    prev_90 = now - timedelta(days=180)
    domains = []
    for key, visits in groups.items():
        days = {v.ts.date() for v in visits}
        recent = [v for v in visits if v.ts >= last_90]
        previous = [v for v in visits if prev_90 <= v.ts < last_90]
        months: dict[str, int] = defaultdict(int)
        for v in visits:
            months[v.ts.strftime("%Y-%m")] += 1

        if recent or previous:
            trend = (len(recent) - len(previous)) / max(len(recent), len(previous))
        else:
            trend = -1.0

        last_seen = max(v.ts for v in visits)
        billing = sorted({v.path for v in visits if _is_billing(v.path, keywords)})
        counts: dict[str, int] = defaultdict(int)
        for v in visits:
            counts[v.path] += 1
        sample = [p for p, _ in sorted(counts.items(), key=lambda item: item[1], reverse=True)[:8]]
        subscription = sorted(p for p in counts if SUBSCRIPTION_PATH.search(p))
        domains.append(DomainUsage(
            key=key,
            hosts=sorted({v.host for v in visits})[:20],
            visits=len(visits),
            active_days=len(days),
            first_seen=min(v.ts for v in visits),
            last_seen=last_seen,
            days_since_last_use=max((now - last_seen).days, 0),
            visits_90=len(recent),
            active_days_90=len({v.ts.date() for v in recent}),
            trend=round(trend, 3),
            months=dict(sorted(months.items())),
            billing_paths=billing[:10],
            rare=len(visits) <= rare_max,
            sample_paths=sample,
            subscription_paths=subscription[:10],
        ))

    domains.sort(key=lambda d: d.visits, reverse=True)
    return Output(domains=domains, total_visits=len(inp.visits))
