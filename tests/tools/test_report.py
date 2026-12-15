"""report tests: monthly and yearly totals, other currencies, missing amounts."""

from decimal import Decimal

from _helpers import sub

from core.registry import tools


def test_totals_monthly_and_yearly():
    subs = [sub("Netflix", 49, 3), sub("Microsoft 365", 429.99, 10, period="yearly"), sub("No history", 10)]
    out = tools.call("report", subscriptions=subs)
    assert [r.name for r in out.rows] == ["Netflix", "Microsoft 365", "No history"]
    m365 = out.rows[1]
    assert m365.monthly_price == Decimal("35.83") and m365.yearly_price == Decimal("429.99")
    assert out.total_monthly == Decimal("94.83")
    assert out.total_yearly == Decimal("1137.99")
    assert out.rows[2].last_used is None and out.notes


def test_other_currency_not_summed():
    foreign = sub("US App", 10, 5).model_copy(update={"currency": "USD"})
    out = tools.call("report", subscriptions=[sub("Netflix", 49, 3), foreign])
    assert out.total_monthly == Decimal("49.00")
    assert any("USD" in n for n in out.notes)


def test_missing_prices_are_listed():
    from core.models import Subscription

    out = tools.call("report", subscriptions=[sub("Netflix", 49, 3), Subscription(name="HBO Max")])
    assert out.missing_prices == ["HBO Max"] and out.total_monthly == Decimal("49.00")
    assert out.rows[-1].monthly_price is None
