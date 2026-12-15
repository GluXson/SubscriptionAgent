"""solver tests: best of the overlapping ones, missing data does not cut, always two different variants, remove/keep list."""

from decimal import Decimal

from _helpers import ASSESSMENT, preferences, scored, sub, user_case

from core.models import Preferences
from core.registry import tools


def solve(prefs=None, subs=None, groups=None):
    prefs = prefs or preferences()
    items = scored(subs or user_case(), prefs)
    kwargs = {"groups": groups} if groups is not None else {}
    return {s.strategy: s for s in tools.call("solver", items=items, preferences=prefs, **kwargs).selections}


def test_best_of_overlapping_services_stays(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    balanced = solve()["balanced"]
    assert "Netflix" in balanced.keep and {"HBO Max", "Disney+"} <= set(balanced.cancel)
    assert "YouTube Premium" in balanced.keep
    reason = next(d.reason for d in balanced.decisions if d.name == "HBO Max")
    assert "Overlaps with Netflix" in reason
    netflix = next(d.reason for d in balanced.decisions if d.name == "Netflix")
    assert "Best of the services for: series and films" in netflix


def test_missing_usage_does_not_cancel(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    balanced = solve()["balanced"]
    assert "Xbox Game Pass" in balanced.keep


def test_protected_services_are_never_cancelled(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    for selection in solve().values():
        assert "Spotify" in selection.keep and "Adobe CC" in selection.keep


def test_always_two_different_variants_and_full_flat_list(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    out = solve()
    balanced, thrifty = out["balanced"], out["thrifty"]
    assert set(balanced.cancel) < set(thrifty.cancel)
    for selection in out.values():
        names = [d.name for d in selection.decisions]
        assert sorted(names) == sorted(s.name for s in user_case())
        assert all(d.reason for d in selection.decisions)
        assert selection.monthly_savings == sum((d.monthly_price for d in selection.decisions if d.action == "cancel"),
                                                Decimal(0))


def test_duplicates_slider_off_keeps_overlapping_in_balanced(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    out = solve(preferences(dedupe=-1.0))
    assert "HBO Max" not in out["balanced"].cancel or out["balanced"].cancel == []
    assert "HBO Max" in out["thrifty"].cancel


def test_without_model_decision_uses_usage_and_price():
    out = solve()
    assert any("Without the language model" in n for n in out["balanced"].notes)
    assert "Xbox Game Pass" in out["balanced"].keep and "Netflix" in out["balanced"].keep
    assert set(out["balanced"].cancel) != set(out["thrifty"].cancel)


def test_bolder_threshold_cuts_more():
    subs = [sub("A", 30, 100, active_90=0), sub("B", 30, 20, active_90=5), sub("C", 30, 1, active_90=40)]
    careful = solve(Preferences(cut_threshold=0.25), subs, groups=[])["balanced"]
    bold = solve(Preferences(cut_threshold=0.5), subs, groups=[])["balanced"]
    assert set(careful.cancel) <= set(bold.cancel) and "C" in bold.keep
