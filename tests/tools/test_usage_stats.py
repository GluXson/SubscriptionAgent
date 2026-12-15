"""usage_stats tests: aggregating visits per site and the usage trend."""

from _helpers import NOW, days_ago

from core.models import Visit
from core.registry import tools


def visits(host, path, *days):
    return [Visit(host=host, path=path, ts=days_ago(d)) for d in days]


def test_aggregates_per_site_and_catalog_host():
    data = (
        visits("www.netflix.com", "/browse", 1, 1, 3, 10, 100)
        + visits("www.netflix.com", "/youraccount", 50)
        + visits("mail.google.com", "/mail", 1, 2)
        + visits("one.google.com", "/storage", 30)
        + visits("rare.pl", "/", 7)
    )
    out = tools.call("usage_stats", visits=data, now=NOW, rare_max_visits=2,
                     billing_keywords=["youraccount", "account"])
    by_key = {d.key: d for d in out.domains}

    netflix = by_key["netflix.com"]
    assert netflix.visits == 6
    assert netflix.active_days == 5
    assert netflix.days_since_last_use == 1
    assert netflix.visits_90 == 5 and netflix.active_days_90 == 4
    assert netflix.billing_paths == ["/youraccount"]
    assert sum(netflix.months.values()) == 6
    assert not netflix.rare

    assert "one.google.com" in by_key and by_key["google.com"].visits == 2
    assert by_key["rare.pl"].rare
    assert out.total_visits == len(data)


def test_trend_drops_to_minus_one_without_recent_visits():
    out = tools.call("usage_stats", visits=visits("www.max.com", "/", 200, 210, 220), now=NOW)
    usage = out.domains[0]
    assert usage.key == "max.com"
    assert usage.trend == -1.0
    assert usage.days_since_last_use == 200
