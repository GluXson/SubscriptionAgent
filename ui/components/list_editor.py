"""Subscription summary with editing of all data.

Columns from the left: service, plan, amount, billing period, last use (date from a calendar),
"Keep subscription" (checkbox) and X (removal with confirmation). A plan that implies a period (from the catalog
or typed, e.g. "yearly") sets the billing period - the user can change it afterwards.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Callable

from nicegui import ui

from core.catalog import load_catalog, plan_period
from core.models import Subscription, UsageSummary, money
from ui.components.forms import PERIODS
from ui.components.money import SYMBOLS, format_amount, money_input
from ui.components.texts import pln

FIELD = "dense outlined hide-bottom-space"

OTHER = "__inny__"
COLUMNS = (("Service", "w-40"), ("Plan", "w-44"), ("Amount", "w-28"), ("Billing period", "w-36"),
           ("Last used", "w-40"), ("Keep subscription", "w-20 text-center"), ("", "w-8"))


def plan_label(plan) -> str:
    """Plan name with the price in its currency and period, e.g. "Yearly (59.90 PLN / year)"."""
    if plan.price is None:
        return plan.name
    period = "year" if plan.period == "yearly" else "month"
    return f"{plan.name} ({format_amount(plan.price)} {SYMBOLS.get(plan.currency, plan.currency)} / {period})"


def _plans(sub: Subscription):
    service = next((s for s in load_catalog() if s.id == sub.service_id), None) if sub.service_id else None
    return service.plans if service else []


def _last_used(sub: Subscription) -> str:
    if sub.usage and sub.usage.last_used:
        return sub.usage.last_used.isoformat()
    return ""


def set_last_used(sub: Subscription, value: str | None, today: date | None = None) -> bool:
    """Sets the last-use date (YYYY-MM-DD or empty). Returns False for an invalid date."""
    today = today or date.today()
    usage = sub.usage or UsageSummary()
    if not value:
        sub.usage = usage.model_copy(update={"last_used": None, "days_since_last_use": None})
        return True
    try:
        chosen = date.fromisoformat(value.strip())
    except ValueError:
        return False
    if chosen > today:
        return False
    sub.usage = usage.model_copy(update={"last_used": chosen, "days_since_last_use": (today - chosen).days})
    return True


class ListEditor:
    def __init__(self, subscriptions: list[Subscription], done: Callable[[list[Subscription]], None]):
        self.items = [s.model_copy(deep=True) for s in subscriptions]
        self.done = done
        self.closed = False
        with ui.card().classes("w-full") as self.card:
            with ui.row().classes("w-full items-center"):
                ui.label("Subscription summary").classes("text-base font-semibold")
                ui.space()
                self.totals = ui.label("").classes("text-sm font-semibold text-green-400")
            ui.label("You can change any field. \"Keep subscription\" excludes a service from cancellation. "
                     "You can also type a correction in the field at the bottom.").classes("text-xs muted")
            self.rows = ui.column().classes("w-full gap-0")
            with ui.row().classes("w-full gap-2 pt-2"):
                ui.button("Add row", icon="add", on_click=self._add_row).props("flat no-caps color=green")
                ui.space()
                ui.button("Next", icon="arrow_forward", on_click=self._next).props("unelevated no-caps").classes("grad")
        self.render()

    def render(self) -> None:
        self.rows.clear()
        with self.rows:
            if not self.items:
                ui.label("The list is empty - add a row.").classes("text-sm py-2")
                return self._update_totals()
            with ui.row().classes("w-full items-center gap-2 no-wrap text-[11px] muted px-1"):
                for text, width in COLUMNS:
                    ui.label(text).classes(width)
            for sub in self.items:
                self._row(sub)
        self._update_totals()

    def _row(self, sub: Subscription) -> None:
        with ui.row().classes("w-full items-center gap-2 no-wrap py-2 px-1").style("border-top:1px solid #3a3f45"):
            name_input = ui.input(value=sub.name, placeholder="service name").props(FIELD).classes("w-40")

            plans = _plans(sub)
            plan_select = None
            if plans:
                options = {p.name: plan_label(p) for p in plans} | {OTHER: "other / don't know"}
                plan_select = ui.select(options, value=sub.plan if sub.plan in options else None,
                                        label=None if sub.plan else "choose a plan").props(FIELD).classes("w-44")
            plan_text = None
            if not plans:
                plan_text = ui.input(value=sub.plan or "", placeholder="plan (optional)").props(FIELD).classes("w-44")

            def on_price(amount, s=sub):
                s.price = money(amount) if amount is not None and amount > 0 else None
                self._update_totals()

            price = money_input(sub.price, on_change=on_price, currency=sub.currency).props(FIELD).classes("w-28")
            period = ui.select(PERIODS, value=sub.period).props(FIELD).classes("w-36")

            with ui.input(value=_last_used(sub), placeholder="rrrr-mm-dd",
                          validation={"Invalid date": lambda v, s=sub: set_last_used(s.model_copy(), v)}) \
                    .props(f"{FIELD} clearable").classes("w-40") as last_used:
                with ui.menu().props("no-parent-event") as menu:
                    today = date.today().strftime("%Y/%m/%d")
                    ui.date(mask="YYYY-MM-DD").bind_value(last_used) \
                        .props(f":options=\"d => d <= '{today}'\" color=green")
                with last_used.add_slot("append"):
                    ui.icon("event").on("click", menu.open).classes("cursor-pointer text-green-400")
            last_used.on_value_change(lambda e, s=sub: set_last_used(s, e.value))

            name_input.on_value_change(lambda e, s=sub: setattr(s, "name", e.value or ""))

            with ui.element("div").classes("w-20 flex justify-center"):
                ui.checkbox(value=sub.keep, on_change=lambda e, s=sub: setattr(s, "keep", e.value)) \
                    .props("color=green").tooltip("Keep subscription")
            ui.button(icon="close", on_click=lambda s=sub: self._confirm_delete(s)) \
                .props("flat round dense color=red-4").classes("w-8").tooltip("Remove from the list")

            def on_period(e, s=sub):
                s.period = e.value
                self._update_totals()

            period.on_value_change(on_period)
            if sub.price is None:
                price.validate()

            if plan_text is not None:
                def on_plan_text(e, s=sub, period=period):
                    s.plan = (e.value or "").strip() or None
                    implied = plan_period(s.plan, s.service_id)
                    if implied and implied != period.value:
                        period.value = implied

                plan_text.on_value_change(on_plan_text)

            if plan_select is not None:
                def on_plan(e, s=sub, price=price, period=period, plans=plans):
                    chosen = next((p for p in plans if p.name == e.value), None)
                    s.plan = chosen.name if chosen else None
                    if chosen:
                        if chosen.currency != s.currency:
                            s.currency = chosen.currency
                            price.props(f'suffix="{SYMBOLS.get(chosen.currency, chosen.currency)}"')
                        if chosen.contract:
                            s.contract = chosen.contract
                        if chosen.price is not None:
                            price.value = format_amount(chosen.price)
                        period.value = chosen.period

                plan_select.on_value_change(on_plan)

    def _update_totals(self) -> None:
        monthly = sum((s.monthly_price for s in self.items if s.monthly_price is not None and s.currency == "PLN"),
                      Decimal(0))
        missing = sum(1 for s in self.items if s.price is None)
        foreign = sorted({s.currency for s in self.items if s.price is not None and s.currency != "PLN"})
        text = f"Total: {pln(monthly)} / month · {pln(money(monthly * 12))} / year"
        text += f" · no amount: {missing}" if missing else ""
        self.totals.text = text + (f" · outside the total (other currency: {', '.join(foreign)})" if foreign else "")

    def _add_row(self) -> None:
        self.items.append(Subscription(name="", source="user"))
        self.render()

    async def _confirm_delete(self, sub: Subscription) -> None:
        with self.card, ui.dialog() as dialog, ui.card():
            ui.label(f"Remove \"{sub.name or 'this item'}\" from the list?")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=lambda: dialog.submit(False)).props("flat no-caps color=grey-5")
                ui.button("Remove", on_click=lambda: dialog.submit(True)).props("no-caps color=red-5")
        confirmed = await dialog
        dialog.delete()
        if confirmed and sub in self.items:
            self.items.remove(sub)
            self.render()

    def _next(self) -> None:
        self.items = [s for s in self.items if s.name.strip() or s.price is not None]
        if not self.items:
            ui.notify("The list is empty - add at least one subscription.", type="warning")
            return self.render()
        incomplete = [s.name or "(no name)" for s in self.items if not s.complete]
        if incomplete:
            ui.notify("Fill in the name and amount for: " + ", ".join(incomplete), type="warning", multi_line=True)
            return
        self.close()
        self.done(self.items)

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            self.card.delete()
