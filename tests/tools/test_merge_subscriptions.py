"""Testy merge_subscriptions: laczenie zrodel bez dubli i bez nadpisywania recznych kwot."""

from decimal import Decimal

from core.models import Subscription, UsageSummary
from core.registry import tools

HISTORY = Subscription(name="Netflix", service_id="netflix", source="history", contract="monthly",
                       usage=UsageSummary(days_since_last_use=3))


def test_invoice_fills_price_of_history_entry():
    invoice = Subscription(name="Netflix", price=Decimal("49.99"), service_id="netflix", source="invoice")
    out = tools.call("merge_subscriptions", current=[HISTORY], new=[invoice])
    assert len(out.subscriptions) == 1 and out.merged == ["Netflix"]
    netflix = out.subscriptions[0]
    assert netflix.price == Decimal("49.99") and netflix.source == "invoice"
    assert netflix.usage.days_since_last_use == 3


def test_manual_price_is_not_overwritten():
    manual = HISTORY.model_copy(update={"price": Decimal("33"), "source": "user"})
    invoice = Subscription(name="netflix", price=Decimal("49.99"), source="invoice")
    out = tools.call("merge_subscriptions", current=[manual], new=[invoice])
    assert out.subscriptions[0].price == Decimal("33")


def test_new_items_are_added_once():
    a = Subscription(name="Tidal", price=Decimal("29.99"))
    out = tools.call("merge_subscriptions", current=[HISTORY], new=[a, a.model_copy()])
    assert [s.name for s in out.subscriptions] == ["Netflix", "Tidal"]
    assert out.added == ["Tidal"] and out.merged == ["Tidal"]


def test_changes_describe_what_files_added():
    from decimal import Decimal

    from core.models import Subscription

    history = [Subscription(name="Netflix", service_id="netflix", source="history"),
               Subscription(name="Spotify", price=Decimal("26.99"), source="user")]
    new = [Subscription(name="Netflix", service_id="netflix", price=Decimal(49), source="invoice"),
           Subscription(name="Spotify", price=Decimal("29.99"), source="invoice"),
           Subscription(name="Audible", price=Decimal("39.90"), source="invoice")]
    out = tools.call("merge_subscriptions", current=history, new=new)
    assert out.changes == ["Netflix: uzupełniono kwotę 49,00 zł / mies. w pozycji z historii.",
                           "Spotify: zostaje Twoja kwota 26,99 zł / mies. (w pliku: 29,99 zł / mies.).",
                           "Audible: nowa pozycja – 39,90 zł / mies."]
