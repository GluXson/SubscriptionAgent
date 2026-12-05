"""Testy apply_corrections: poprawki z regul i z LLM, odrzucanie zmyslonych kwot."""

from decimal import Decimal

from _helpers import sub

from core.registry import tools

SUBS = [sub("Netflix", 49, 3), sub("Disney+", 37.99, 100), sub("Spotify", 26.99, 1)]


def test_rules_update_remove_add():
    out = tools.call("apply_corrections", subscriptions=SUBS,
                     text="Netflix kosztuje 33 zł. Usuń Disney+. Dodaj Tidal 29,99 zł miesięcznie")
    by_name = {s.name: s for s in out.subscriptions}
    assert out.source == "rules" and out.understood
    assert by_name["Netflix"].price == Decimal("33") and by_name["Netflix"].source == "user"
    assert "Disney+" not in by_name
    assert by_name["Tidal"].price == Decimal("29.99")


def test_yearly_period_rule():
    out = tools.call("apply_corrections", subscriptions=SUBS, text="Spotify płacę 300 zł rocznie")
    spotify = next(s for s in out.subscriptions if s.name == "Spotify")
    assert spotify.period == "yearly" and spotify.monthly_price == Decimal("25.00")


def test_llm_used_when_rules_do_not_understand(fake_llm):
    fake_llm.respond("parse_corrections", {"changes": [
        {"action": "update", "name": "Netflix", "price": 67, "period": None, "plan": "Premium"},
    ]})
    out = tools.call("apply_corrections", subscriptions=SUBS, text="ten pierwszy mam w wersji premium za 67")
    assert out.source == "llm"
    netflix = next(s for s in out.subscriptions if s.name == "Netflix")
    assert netflix.price == Decimal("67") and netflix.plan == "Premium"


def test_llm_invented_price_is_rejected(fake_llm):
    fake_llm.respond("parse_corrections", {"changes": [
        {"action": "update", "name": "Netflix", "price": 99, "period": None, "plan": None},
    ]})
    out = tools.call("apply_corrections", subscriptions=SUBS, text="zmien plan na lepszy")
    assert not out.understood and out.warnings
    assert out.subscriptions == SUBS


def test_plan_named_yearly_sets_yearly_period():
    out = tools.call("apply_corrections", subscriptions=SUBS, text="Spotify mam plan roczny")
    assert next(s for s in out.subscriptions if s.name == "Spotify").period == "yearly"


def test_llm_plan_only_change_takes_period_from_plan(fake_llm):
    fake_llm.respond("parse_corrections", {"changes": [
        {"action": "update", "name": "Spotify", "price": None, "period": None, "plan": "Premium roczny"}]})
    out = tools.call("apply_corrections", subscriptions=SUBS, text="zmieniłem Spotify na Premium roczny")
    spotify = next(s for s in out.subscriptions if s.name == "Spotify")
    assert spotify.plan == "Premium roczny" and spotify.period == "yearly"


def test_many_changes_in_one_message_are_all_applied(fake_llm):
    fake_llm.respond("parse_corrections", {"changes": [
        {"action": "update", "name": "Netflix", "price": 67, "period": None, "plan": None},
        {"action": "update", "name": "Spotify", "price": 239.88, "period": "yearly", "plan": None},
        {"action": "remove", "name": "Disney+", "price": None, "period": None, "plan": None},
        {"action": "add", "name": "Audible", "price": 39.9, "period": None, "plan": None}]})
    text = "Netflix to 67 zł, Spotify mam rocznie za 239,88, a z Disneya zrezygnowałem; dodaj Audible 39,90"
    out = tools.call("apply_corrections", subscriptions=SUBS, text=text)
    by_name = {s.name: s for s in out.subscriptions}
    assert out.source == "llm" and "Disney+" not in by_name
    assert by_name["Netflix"].price == Decimal("67") and by_name["Audible"].price == Decimal("39.9")
    assert by_name["Spotify"].period == "yearly" and by_name["Spotify"].price == Decimal("239.88")


def test_invented_period_is_rejected(fake_llm):
    fake_llm.respond("parse_corrections", {"changes": [
        {"action": "update", "name": "Netflix", "price": 33, "period": "yearly", "plan": None}]})
    out = tools.call("apply_corrections", subscriptions=SUBS, text="Netflix kosztuje 33 zł")
    netflix = next(s for s in out.subscriptions if s.name == "Netflix")
    assert netflix.price == Decimal("33") and netflix.period == "monthly" and out.source == "rules"


def test_rules_fill_what_the_model_missed(fake_llm):
    fake_llm.respond("parse_corrections", {"changes": [
        {"action": "remove", "name": "Disney+", "price": None, "period": None, "plan": None}]})
    out = tools.call("apply_corrections", subscriptions=SUBS, text="Usuń Disney+. Netflix kosztuje 33 zł")
    by_name = {s.name: s for s in out.subscriptions}
    assert "Disney+" not in by_name and by_name["Netflix"].price == Decimal("33")
