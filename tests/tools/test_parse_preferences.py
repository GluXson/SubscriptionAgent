"""Testy parse_preferences: cel bez kwot -> ustawienia poczatkowe suwakow, kary, uslugi do zachowania."""

from core.models import Preferences
from core.registry import tools

NAMES = ["Netflix", "Spotify", "HBO Max", "Disney+"]


def test_rules_understand_full_sentence_and_ignore_amounts():
    out = tools.call("parse_preferences", subscriptions=NAMES,
                     text="Chcę oszczędzić 100 zł miesięcznie, jak najmniej zmian. Zostaw Spotify. Bez kar.")
    prefs = out.preferences
    assert out.source == "rules" and prefs.keep == ["Spotify"] and prefs.avoid_penalties is True
    assert prefs.answers == {"aggressiveness": -1.0, "penalty": 1.0}
    assert not hasattr(prefs, "savings_target_monthly")


def test_one_platform_sets_duplicates_slider():
    for text in ("Ogranicz liczbę platform do jednej najlepszej", "Jedna do oglądania, jedna do słuchania"):
        prefs = tools.call("parse_preferences", text=text, subscriptions=NAMES).preferences
        assert prefs.answers.get("duplicates") == 1.0 and prefs.dedupe == 1.0


def test_keep_from_text_and_checkboxes_are_combined():
    out = tools.call("parse_preferences", subscriptions=NAMES, text="Tnij śmiało i zostawić Spotify",
                     defaults=Preferences(keep=["Netflix"]))
    assert out.preferences.keep == ["Netflix", "Spotify"] and out.preferences.answers["aggressiveness"] == 1.0


def test_model_fills_what_rules_missed(fake_llm):
    fake_llm.respond("parse_preferences", {"avoid_penalties": None, "aggressiveness": 0.5, "duplicates": None,
                                           "usage": 1.0, "keep": ["HBO Max"]})
    out = tools.call("parse_preferences", subscriptions=NAMES, text="pozbądź się zbędnych rzeczy, HBO zostaje")
    assert out.source == "llm" and out.preferences.answers == {"aggressiveness": 0.5, "usage": 1.0}
    assert out.preferences.keep == ["HBO Max"]


def test_model_invented_duplicates_and_keep_are_rejected(fake_llm):
    bad = {"avoid_penalties": None, "aggressiveness": None, "duplicates": 1.0, "usage": None, "keep": ["Netflix"]}
    fake_llm.respond("parse_preferences", bad, {**bad, "duplicates": None}, {**bad, "duplicates": None, "keep": []})
    out = tools.call("parse_preferences", subscriptions=NAMES, text="Tnij koszty, Disneya nie ruszaj")
    assert fake_llm.calls_for("parse_preferences") == 3
    assert "duplicates" not in out.preferences.answers and "Netflix" not in out.preferences.keep


def test_empty_goal_changes_nothing():
    out = tools.call("parse_preferences", subscriptions=NAMES, text="  ")
    assert out.source == "defaults" and out.preferences.answers == {}
