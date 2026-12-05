"""Testy goal_suggestions: obserwacje bez kwot, kafelki z modelu walidowane (bez kwot), szablon, "zostaw"."""

from _helpers import ASSESSMENT, user_case

from core.registry import tools

GOOD = {"tiles": [
    {"title": "Jedna platforma z serialami", "goal": "Chcę zostawić jedną platformę z serialami – tę, która daje najwięcej za swoją cenę."},
    {"title": "Porządki bez rewolucji", "goal": "Chcę uporządkować subskrypcje ostrożnie, tylko to, co oczywiste."}]}
WITH_AMOUNT = {"tiles": [
    {"title": "Jedna platforma", "goal": "Chcę zostawić jedną platformę i oszczędzić 77,98 zł miesięcznie."},
    GOOD["tiles"][1]]}


def test_hints_have_no_amounts(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    hints = tools.call("goal_suggestions", subscriptions=user_case()).hints
    kinds = [h.kind for h in hints]
    assert kinds[0] == "overlap" and "unused" in kinds and "value" in kinds
    assert hints[0].needs == ["seriale i filmy"] and not hasattr(hints[0], "savings")


def test_template_tiles_have_no_digits():
    out = tools.call("goal_suggestions", subscriptions=user_case())
    assert out.source == "template" and len(out.tiles) == 2
    assert not any(ch.isdigit() for t in out.tiles for ch in t.title + t.goal)
    parsed = tools.call("parse_preferences", text=out.tiles[0].goal, subscriptions=[s.name for s in user_case()])
    assert parsed.preferences.answers


def test_llm_tiles_with_amounts_are_rejected(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    fake_llm.respond("suggest_goals", WITH_AMOUNT, GOOD)
    out = tools.call("goal_suggestions", subscriptions=user_case())
    assert out.source == "llm" and out.tiles[0].title == "Jedna platforma z serialami"
    assert "kwot" in fake_llm.calls[-1][1][-1]["content"]


def test_keep_is_respected_and_empty_input(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    subs = [s.model_copy(update={"keep": s.name == "Netflix"}) for s in user_case()]
    bad = {"tiles": [{"title": "Bez Netflixa", "goal": "Chcę zrezygnować z Netflix, bo się dubluje."}, GOOD["tiles"][1]]}
    fake_llm.respond("suggest_goals", bad, bad, bad)
    out = tools.call("goal_suggestions", subscriptions=subs)
    assert out.source == "template"
    assert tools.call("goal_suggestions", subscriptions=[]).tiles == []
