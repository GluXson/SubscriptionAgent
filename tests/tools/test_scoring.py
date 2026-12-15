"""scoring tests: value for money more important than usage, missing data neutral, protection rules."""

from decimal import Decimal

from _helpers import ASSESSMENT, preferences, scored, sub, user_case

from core.models import Preferences, Subscription
from core.registry import tools


def test_value_matters_more_than_usage(fake_llm):
    fake_llm.respond("group_services", {
        "services": [{"name": "Cinema", "does": "films", "known": True, "value": 5, "value_reason": "A lot for this price."},
                     {"name": "Games", "does": "games", "known": True, "value": 2, "value_reason": "Little for this price."}],
        "groups": []})
    items = {i.subscription.name: i for i in scored([sub("Cinema", 30, 200, active_90=0), sub("Games", 30, 0, active_90=15)],
                                                     Preferences())}
    assert items["Cinema"].keep_score > items["Games"].keep_score
    assert items["Cinema"].value == 5 and items["Cinema"].value_reason


def test_missing_usage_is_neutral_not_a_reason_to_cancel():
    items = scored([Subscription(name="No history", price=Decimal(40)), sub("Unused", 40, 200, active_90=0)],
                   Preferences())
    by_name = {i.subscription.name: i for i in items}
    assert by_name["No history"].keep_score >= Preferences().cut_threshold
    assert by_name["No history"].keep_score > by_name["Unused"].keep_score
    assert any("No usage data" in w for w in by_name["No history"].warnings)


def test_protection_rules(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    items = {i.subscription.name: i for i in scored(user_case(), preferences())}
    assert not items["Spotify"].eligible and "Keep subscription" in items["Spotify"].reasons[0]
    assert not items["Adobe CC"].eligible and "penalty" in items["Adobe CC"].reasons[0]
    assert items["Netflix"].eligible and items["Xbox Game Pass"].eligible
    priceless = tools.call("scoring", subscriptions=[Subscription(name="X")], preferences=Preferences()).items[0]
    assert not priceless.eligible and "No amount" in priceless.reasons[0]


def test_foreign_currency_is_compared_approximately():
    items = scored([Subscription(name="Adobe", price=Decimal("80.61"), currency="EUR"), sub("Tania", 10)], Preferences())
    adobe = next(i for i in items if i.subscription.name == "Adobe")
    assert adobe.components["price"] == 0.0 and any("EUR" in w for w in adobe.warnings)
