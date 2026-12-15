"""summarize_preferences tests: template without amounts or multipliers, validation of the model summary."""

from core.models import Preferences
from core.registry import tools

PREFS = Preferences(keep=["Spotify"], avoid_penalties=True, answers={"duplicates": 1.0, "usage": -0.5})


def test_template_has_no_amounts_or_multipliers():
    out = tools.call("summarize_preferences", preferences=PREFS)
    assert out.source == "template"
    assert "Spotify" in out.text and "overlap" in out.text and "two variants" in out.text
    assert "PLN" not in out.text and "×" not in out.text and "multiplier" not in out.text


def test_llm_summary_is_validated(fake_llm):
    with_amount = "You want to save 100 PLN a month. I won't touch Spotify and I avoid penalties."
    no_keep = "I'll judge the services by how much they give for their price. I avoid penalties for early cancellation."
    good = ("I'll judge each service by how much it gives for its price. Of the overlapping ones I'll keep the best. "
            "I won't touch Spotify and I avoid penalties.")
    fake_llm.respond("summarize_preferences", with_amount, no_keep, good)
    out = tools.call("summarize_preferences", preferences=PREFS)
    assert out.source == "llm" and out.text == good
    assert fake_llm.calls_for("summarize_preferences") == 3
