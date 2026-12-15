"""Amount field: digits go before the decimal point, '.' or ',' moves the cursor past the point,
after leaving the field the value is padded to 2 decimal places, a third decimal place is blocked.

Key handling runs in the browser (no lag), formatting after leaving the field - in Python.
"""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Callable

from nicegui import ui

KEYDOWN_JS = r"""(e) => {
  const el = e.target; const v = el.value || '';
  const a = el.selectionStart ?? v.length; const b = el.selectionEnd ?? a;
  const sep = v.indexOf('.');
  const put = (text, caret) => {
    el.value = text; el.dispatchEvent(new Event('input', {bubbles: true}));
    requestAnimationFrame(() => el.setSelectionRange(caret, caret));
  };
  if (e.key === '.' || e.key === ',' || e.key === 'Decimal') {
    e.preventDefault();
    if (sep >= 0) { el.setSelectionRange(sep + 1, sep + 1); return; }
    const left = v.slice(0, a) || '0';
    put(left + '.' + v.slice(b).replace(/[.,]/g, ''), left.length + 1);
    return;
  }
  if (/^[0-9]$/.test(e.key)) {
    if (sep >= 0 && a > sep && a === b && v.length - sep - 1 >= 2) e.preventDefault();  // at most 2 decimal places
    return;
  }
  if (e.key.length === 1 && !e.ctrlKey && !e.metaKey) e.preventDefault();   // digits and the decimal separator only
}"""

CENT = Decimal("0.01")


def parse_amount(text: str | None) -> Decimal | None:
    if text is None:
        return None
    cleaned = re.sub(r"[^\d,.]", "", str(text)).replace(",", ".")
    if not cleaned or cleaned == ".":
        return None
    whole, _, fraction = cleaned.partition(".")
    fraction = fraction.replace(".", "")[:2]
    try:
        return Decimal(f"{whole or '0'}.{fraction or '0'}").quantize(CENT, rounding=ROUND_HALF_UP)
    except InvalidOperation:
        return None


def format_amount(value: Decimal | float | None) -> str:
    if value is None:
        return ""
    return f"{Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP):.2f}"


SYMBOLS = {"PLN": "PLN", "EUR": "€", "USD": "$", "GBP": "£"}


def money_input(value: Decimal | float | None = None, label: str | None = None,
                on_change: Callable[[Decimal | None], None] | None = None, required: bool = True,
                currency: str = "PLN") -> ui.input:
    field = ui.input(label, value=format_amount(value), placeholder="0.00",
                     validation={"Fill in the amount": lambda v: (parse_amount(v) or 0) > 0} if required else None) \
        .props(f'inputmode=decimal suffix="{SYMBOLS.get(currency, currency)}"')
    field.on("keydown", js_handler=KEYDOWN_JS)

    def changed(e) -> None:
        if on_change:
            on_change(parse_amount(e.value))

    def blur() -> None:
        amount = parse_amount(field.value)
        text = format_amount(amount) if amount is not None else ""
        if text != (field.value or ""):
            field.value = text

    field.on_value_change(changed)
    field.on("blur", blur)
    return field
