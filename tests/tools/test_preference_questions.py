"""preference_questions tests: always 1-5 sliders, only sensible indicators, model choice validated."""

from _helpers import ASSESSMENT, sub, user_case

from core.models import Preferences, Subscription
from core.registry import tools


def keys(out):
    return [q.key for q in out.questions]


def test_rules_pick_only_relevant_indicators():
    out = tools.call("preference_questions", subscriptions=[Subscription(name="A", price=10), Subscription(name="B", price=20)])
    assert 1 <= len(out.questions) <= 5 and keys(out)[0] == "value"
    assert "usage" not in keys(out) and "duplicates" not in keys(out) and "penalty" not in keys(out)
    assert out.source == "rules" and "usage" in out.skipped


def test_always_at_least_one_slider():
    out = tools.call("preference_questions", subscriptions=[Subscription(name="A")])
    assert keys(out) and all(q.question for q in out.questions)


def test_model_chooses_and_is_validated(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    invented = {"indicators": [{"key": "mood", "start": 0, "why": "?"}]}
    good = {"indicators": [
        {"key": "duplicates", "start": 1, "why": "You have three series platforms."},
        {"key": "value", "start": 0, "why": "The main criterion."},
        {"key": "penalty", "start": 0.5, "why": "Adobe has a contract with a penalty."}]}
    fake_llm.respond("choose_indicators", invented, good)
    out = tools.call("preference_questions", subscriptions=user_case(), goal="one platform for series")
    assert out.source == "llm" and keys(out) == ["duplicates", "value", "penalty"]
    assert out.questions[0].default == 1.0 and out.questions[0].help == "You have three series platforms."
    assert fake_llm.calls_for("choose_indicators") == 2


def test_starts_from_goal_take_precedence(fake_llm):
    fake_llm.respond("group_services", ASSESSMENT)
    fake_llm.respond("choose_indicators", {"indicators": [{"key": "aggressiveness", "start": 1, "why": "You cut."}]})
    out = tools.call("preference_questions", subscriptions=user_case(), goal="carefully",
                     preferences=Preferences(answers={"aggressiveness": -1.0}))
    assert out.questions[0].default == -1.0


def test_usage_indicator_needs_usage_data():
    out = tools.call("preference_questions", subscriptions=[sub("A", 10, 5), sub("B", 20, 90)])
    assert "usage" in keys(out)
