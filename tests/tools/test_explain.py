"""explain tests: template without a model, fixing a wrong number, rejection by the verifier."""

from _helpers import preferences, scored, sub

from core.registry import tools

GOOD = ("I suggest cancelling HBO Max - it has not been used for a long time. "
        "You will save 39.99 PLN per month, that is 479.88 PLN per year.")
BAD = "Cancel HBO Max. You will save 150 PLN per month."


def prepared():
    prefs = preferences()
    items = scored([sub("Netflix", 49, 2, active_90=25), sub("HBO Max", 39.99, 170, active_90=0)], prefs)
    sels = tools.call("solver", items=items, preferences=prefs).selections
    variants = tools.call("variants", selections=sels, preferences=prefs).variants
    return prefs, items, variants


def test_template_without_llm():
    prefs, items, variants = prepared()
    out = tools.call("explain", variants=variants, items=items, preferences=prefs)
    variant = out.variants[0]
    assert variant.explanation_source == "template"
    assert "39.99 PLN" in variant.explanation and "HBO Max" in variant.explanation
    assert variant.verification.ok is True


def test_wrong_number_is_corrected_by_retry(fake_llm):
    fake_llm.respond("explain_result", BAD, GOOD)
    fake_llm.respond("verify_explanation", {"ok": True, "issues": []})
    prefs, items, variants = prepared()
    out = tools.call("explain", variants=variants, items=items, preferences=prefs)
    variant = out.variants[0]
    assert fake_llm.calls_for("explain_result") >= 2
    assert variant.explanation_source == "llm" and variant.explanation == GOOD
    assert variant.verification.ok is True


def test_independent_verifier_rejects_text(fake_llm):
    fake_llm.respond("explain_result", GOOD)
    fake_llm.respond("verify_explanation", {"ok": False, "issues": ["The text suggests a penalty that is not in the data."]})
    prefs, items, variants = prepared()
    out = tools.call("explain", variants=variants, items=items, preferences=prefs)
    variant = out.variants[0]
    assert variant.explanation_source == "template"
    assert variant.verification.ok is False and variant.verification.issues
