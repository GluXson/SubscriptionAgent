"""Testy detect_subscriptions: katalog, klasyfikacja LLM, pytania bez modelu, plan awaryjny."""

from _helpers import NOW, days_ago, recorded

from core.models import Visit
from core.registry import tools


def usage_for(spec: dict[tuple[str, str], list[int]]):
    data = [Visit(host=h, path=p, ts=days_ago(d)) for (h, p), days in spec.items() for d in days]
    return tools.call("usage_stats", visits=data, now=NOW).domains


USAGE = {
    ("www.netflix.com", "/browse"): [1, 5, 9],
    ("www.youtube.com", "/watch"): [1, 2, 3, 4],
    ("www.youtube.com", "/paid_memberships"): [20],
    ("kino-online.example", "/account"): [1, 2, 3, 4, 5, 6],
    ("www.wiadomosci.example", "/"): [1, 2, 3, 4, 5, 6, 7],
    ("www.spotify.com", "/"): [3],
}


def test_catalog_and_llm_classification(fake_llm):
    fake_llm.respond("classify_domains", recorded("classify_domains_yes"))
    out = tools.call("detect_subscriptions", usage=usage_for(USAGE))

    assert [s.name for s in out.confirmed] == ["Netflix"]
    netflix = out.confirmed[0]
    assert netflix.source == "history" and netflix.price is None
    assert netflix.service_id == "netflix" and netflix.usage.days_since_last_use == 1

    names = {c.name for c in out.uncertain}
    assert names == {"YouTube Premium", "Kino Online"}
    youtube = next(c for c in out.uncertain if c.name == "YouTube Premium")
    assert youtube.plans and "strony abonamentu" in youtube.reason
    assert out.llm_classified == 2
    assert fake_llm.calls_for("classify_domains") == 1


def test_without_llm_only_subscription_traces_become_questions():
    usage = usage_for({**USAGE, ("kino-online.example", "/subscription"): [2]})
    out = tools.call("detect_subscriptions", usage=usage)
    unknown = next(c for c in out.uncertain if c.key == "kino-online.example")
    assert unknown.name == "kino-online.example" and "/subscription" in unknown.reason
    assert out.llm_classified == 0
    plain = tools.call("detect_subscriptions", usage=usage_for(USAGE))
    assert all(c.key != "kino-online.example" for c in plain.uncertain)


def test_llm_no_is_ignored(fake_llm):
    fake_llm.respond("classify_domains", {"domains": [
        {"domain": "kino-online.example", "kind": "none", "service_name": "kino-online.example"},
        {"domain": "wiadomosci.example", "kind": "none", "service_name": "wiadomosci.example"}]})
    out = tools.call("detect_subscriptions", usage=usage_for(USAGE))
    assert all(c.key != "kino-online.example" for c in out.uncertain)


def test_llm_missing_domain_is_rejected_and_falls_back(fake_llm):
    fake_llm.respond("classify_domains", {"domains": []})
    out = tools.call("detect_subscriptions", usage=usage_for(USAGE))
    assert fake_llm.calls_for("classify_domains") == 2
    assert all(c.key != "kino-online.example" for c in out.uncertain)


SHOPPING = {
    ("www.google.com", "/search"): list(range(1, 60)),
    ("myaccount.google.com", "/payments"): [3, 9],
    ("allegro.pl", "/oferta/telefon"): [1, 4, 8, 12, 20, 30],
    ("allegro.pl", "/moje-allegro/smart"): [40],
    ("www.mediaexpert.pl", "/koszyk"): [2, 3, 5, 7, 9, 11],
    ("www.mediaexpert.pl", "/konto/zamowienia"): [2, 4],
    ("www.cinema-city.pl", "/repertuar"): [5, 6, 30, 31, 60],
    ("gemini.google.com", "/app"): [1, 2, 3, 4, 5, 6, 7],
}


def test_search_engine_and_shops_without_programs_are_not_questions(fake_llm):
    fake_llm.respond("classify_domains", {"domains": [
        {"domain": "google.com", "kind": "none", "service_name": "google.com"},
        {"domain": "mediaexpert.pl", "kind": "none", "service_name": "mediaexpert.pl"}]})
    out = tools.call("detect_subscriptions", usage=usage_for(SHOPPING))
    names = {c.name for c in out.uncertain}
    assert "Allegro Smart!" in names and "Google AI (Gemini)" in names and "Cinema City Unlimited" in names
    assert not any(c.key in ("google.com", "mediaexpert.pl") for c in out.uncertain)
    allegro = next(c for c in out.uncertain if c.name == "Allegro Smart!")
    assert "strony abonamentu" in allegro.reason and any(p.period == "yearly" for p in allegro.plans)


def test_shop_with_paid_program_asks_about_the_program(fake_llm):
    usage = usage_for({("www.empik.example", "/ksiazki"): [1, 2, 3, 4, 5, 6]})
    fake_llm.respond("classify_domains", {"domains": [
        {"domain": "empik.example", "kind": "program", "service_name": "empik.example"}]},
        {"domains": [{"domain": "empik.example", "kind": "program", "service_name": "Empik Premium"}]})
    out = tools.call("detect_subscriptions", usage=usage)
    assert fake_llm.calls_for("classify_domains") == 2
    assert [c.name for c in out.uncertain] == ["Empik Premium"] and "program" in out.uncertain[0].reason


def test_without_model_shops_and_search_are_not_asked():
    out = tools.call("detect_subscriptions", usage=usage_for(SHOPPING))
    assert not any(c.key in ("google.com", "mediaexpert.pl") for c in out.uncertain)
    assert "Allegro Smart!" in {c.name for c in out.uncertain}
