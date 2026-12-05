"""Testy variants: zawsze dwa warianty w stalej kolejnosci."""

from _helpers import ASSESSMENT, preferences, scored, user_case

from core.models import Preferences
from core.registry import tools


def test_always_two_variants(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    prefs = preferences()
    selections = tools.call("solver", items=scored(user_case(), prefs), preferences=prefs).selections
    out = tools.call("variants", selections=selections, preferences=prefs)
    assert [v.selection.strategy for v in out.variants] == ["balanced", "thrifty"]


def test_two_variants_even_when_nothing_to_cut():
    prefs = Preferences(keep=["A"])
    from _helpers import sub

    items = scored([sub("A", 10, 1, active_90=50)], prefs)
    selections = tools.call("solver", items=items, preferences=prefs, groups=[]).selections
    out = tools.call("variants", selections=selections, preferences=prefs)
    assert len(out.variants) == 2 and "takie same" in out.reason
