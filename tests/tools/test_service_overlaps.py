"""service_overlaps tests: groups from the model, validation of names and groups, retry, no model."""

from _helpers import sub

from core.registry import tools

SUBS = [sub("Netflix", 49), sub("Disney+", 37.99), sub("Spotify", 26.99), sub("Audible", 39.9)]
GOOD = {"services": [{"name": "Netflix", "does": "series and films", "known": True, "value": 4, "value_reason": "Big catalogue."},
                     {"name": "Disney+", "does": "series and films", "known": True, "value": 3, "value_reason": "Narrower catalogue."},
                     {"name": "Spotify", "does": "music streaming", "known": True, "value": 4, "value_reason": "Music and podcasts."},
                     {"name": "Audible", "does": "audiobooks", "known": True, "value": 3, "value_reason": "Audiobooks."}],
        "groups": [{"need": "series and films", "members": ["Netflix", "Disney+"]}]}


def test_model_groups_and_descriptions(fake_llm):
    fake_llm.respond("group_services", GOOD)
    out = tools.call("service_overlaps", subscriptions=SUBS)
    assert out.source == "llm" and [g.members for g in out.groups] == [["Netflix", "Disney+"]]
    assert out.does["Audible"] == "audiobooks" and out.value["Netflix"] == 4


def test_value_reason_with_invented_numbers_is_rejected(fake_llm):
    services = [dict(s) for s in GOOD["services"]]
    services[0]["value_reason"] = "Costs 99 PLN, too expensive."
    fake_llm.respond("group_services", {**GOOD, "services": services}, GOOD)
    out = tools.call("service_overlaps", subscriptions=SUBS)
    assert out.source == "llm" and fake_llm.calls_for("group_services") == 2


def test_invalid_answers_are_rejected_and_retried(fake_llm):
    invented = {**GOOD, "groups": [{"need": "music", "members": ["Spotify", "Tidal"]}]}
    twice = {**GOOD, "groups": [{"need": "a", "members": ["Netflix", "Disney+"]},
                                {"need": "b", "members": ["Netflix", "Spotify"]}]}
    missing = {**GOOD, "services": GOOD["services"][:3]}
    fake_llm.respond("group_services", invented, twice, missing, GOOD)
    out = tools.call("service_overlaps", subscriptions=SUBS + [sub("Hulu", 10)])
    assert out.source == "none" and fake_llm.calls_for("group_services") == 3
    fake_llm.respond("group_services", invented, GOOD)
    out = tools.call("service_overlaps", subscriptions=SUBS)
    assert out.source == "llm" and out.groups[0].need == "series and films"


def test_without_model_there_are_no_groups():
    out = tools.call("service_overlaps", subscriptions=SUBS)
    assert out.source == "none" and out.groups == [] and out.value == {}
