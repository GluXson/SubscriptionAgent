"""fuzzy_preferences tests: neutral changes nothing, boldness moves the threshold, gentle multipliers, overlaps, penalties."""

from core.models import Preferences
from core.registry import tools

BASE = Preferences()


def fuzzy(**answers):
    return tools.call("fuzzy_preferences", answers=answers, preferences=BASE)


def test_neutral_answers_change_nothing():
    prefs = fuzzy(value=0, usage=0, aggressiveness=0).preferences
    assert abs(prefs.cut_threshold - 0.35) < 0.01 and prefs.weights == BASE.weights
    assert prefs.dedupe == BASE.dedupe and prefs.avoid_penalties == BASE.avoid_penalties


def test_boldness_is_monotonic_and_mild():
    cuts = [fuzzy(aggressiveness=v).preferences.cut_threshold for v in (-1, -0.5, 0, 0.5, 1)]
    assert cuts == sorted(cuts) and 0.2 <= cuts[0] and cuts[-1] <= 0.55


def test_weight_multipliers_are_mild_and_symmetric():
    high = fuzzy(value=1, usage=-1)
    assert 1.25 <= high.multipliers["value"] <= 1.45 and 0.55 <= high.multipliers["usage"] <= 0.75
    assert high.preferences.weights.value > BASE.weights.value > 0


def test_duplicates_and_penalty_answers():
    prefs = fuzzy(duplicates=-1, penalty=-1).preferences
    assert prefs.dedupe == -1.0 and prefs.avoid_penalties is False
    assert fuzzy(penalty=1).preferences.avoid_penalties is True
    assert fuzzy(value=0.37).preferences.answers == {"value": 0.5}
