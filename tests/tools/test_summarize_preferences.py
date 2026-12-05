"""Testy summarize_preferences: szablon bez kwot i mnoznikow, walidacja streszczenia z modelu."""

from core.models import Preferences
from core.registry import tools

PREFS = Preferences(keep=["Spotify"], avoid_penalties=True, answers={"duplicates": 1.0, "usage": -0.5})


def test_template_has_no_amounts_or_multipliers():
    out = tools.call("summarize_preferences", preferences=PREFS)
    assert out.source == "template"
    assert "Spotify" in out.text and "dublują" in out.text and "dwa warianty" in out.text
    assert "zł" not in out.text and "×" not in out.text and "mnożnik" not in out.text


def test_llm_summary_is_validated(fake_llm):
    with_amount = "Chcesz oszczędzić 100 zł miesięcznie. Nie ruszam Spotify i omijam kary."
    no_keep = "Ocenię usługi po tym, ile dają za swoją cenę. Omijam kary za wcześniejszą rezygnację."
    good = ("Ocenię każdą usługę po tym, ile daje za swoją cenę. Z dublujących się zostawię najlepszą. "
            "Nie ruszam Spotify i omijam kary.")
    fake_llm.respond("summarize_preferences", with_amount, no_keep, good)
    out = tools.call("summarize_preferences", preferences=PREFS)
    assert out.source == "llm" and out.text == good
    assert fake_llm.calls_for("summarize_preferences") == 3
