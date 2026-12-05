"""Testy scoring: wartosc do ceny wazniejsza od uzywania, brak danych neutralny, reguly ochrony."""

from decimal import Decimal

from _helpers import ASSESSMENT, preferences, scored, sub, user_case

from core.models import Preferences, Subscription
from core.registry import tools


def test_value_matters_more_than_usage(fake_llm):
    fake_llm.respond("group_services", {
        "services": [{"name": "Kino", "does": "filmy", "known": True, "value": 5, "value_reason": "Dużo za tę cenę."},
                     {"name": "Gry", "does": "gry", "known": True, "value": 2, "value_reason": "Mało za tę cenę."}],
        "groups": []})
    items = {i.subscription.name: i for i in scored([sub("Kino", 30, 200, active_90=0), sub("Gry", 30, 0, active_90=15)],
                                                     Preferences())}
    assert items["Kino"].keep_score > items["Gry"].keep_score
    assert items["Kino"].value == 5 and items["Kino"].value_reason


def test_missing_usage_is_neutral_not_a_reason_to_cancel():
    items = scored([Subscription(name="Bez historii", price=Decimal(40)), sub("Nieużywana", 40, 200, active_90=0)],
                   Preferences())
    by_name = {i.subscription.name: i for i in items}
    assert by_name["Bez historii"].keep_score >= Preferences().cut_threshold
    assert by_name["Bez historii"].keep_score > by_name["Nieużywana"].keep_score
    assert any("Brak danych o używaniu" in w for w in by_name["Bez historii"].warnings)


def test_protection_rules(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    items = {i.subscription.name: i for i in scored(user_case(), preferences())}
    assert not items["Spotify"].eligible and "Zostaw" in items["Spotify"].reasons[0]
    assert not items["Adobe CC"].eligible and "karą" in items["Adobe CC"].reasons[0]
    assert items["Netflix"].eligible and items["Xbox Game Pass"].eligible
    priceless = tools.call("scoring", subscriptions=[Subscription(name="X")], preferences=Preferences()).items[0]
    assert not priceless.eligible and "Brak kwoty" in priceless.reasons[0]


def test_foreign_currency_is_compared_approximately():
    items = scored([Subscription(name="Adobe", price=Decimal("80.61"), currency="EUR"), sub("Tania", 10)], Preferences())
    adobe = next(i for i in items if i.subscription.name == "Adobe")
    assert adobe.components["price"] == 0.0 and any("EUR" in w for w in adobe.warnings)
