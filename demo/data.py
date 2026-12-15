"""Sample data (mock) for the demo version. Nothing is read from the user's computer.

- Browser history: visits generated relative to today's date (fixed seed - always the same result).
  It contains only catalog domains (plus single, rare visits), so detection does not depend on the model.
- Bank statement: demo/statement_scan.pdf (a scan without a text layer, 3 pages: September -
  November 2026) and a ready-made result of reading it - what the vision model would return.
- Manual adding: rows prefilled in the dialog (yearly subscriptions that are not on the statement).

Later stages (summary, goal, sliders, analysis) run on the real tools.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from core.catalog import load_catalog
from core.models import Subscription, Visit
from core.paths import paths

BROWSER = "Demo browser (mock)"
STATEMENT = Path(__file__).with_name("statement_scan.pdf")
STATEMENT_PAGES = 3
SEED = 2026


@dataclass(frozen=True)
class Habit:
    """How often the demo user visits a service.

    recent / earlier: chance of an active day in the last 90 days / in days 91-180 (this gives the trend),
    last_used: how many days ago the last visit was, extra: (host, path) visited once, e.g. the plan page.
    In paths {n} is replaced with a random number.
    """

    hosts: tuple[str, ...]
    paths: tuple[str, ...]
    recent: float
    earlier: float
    last_used: int
    extra: tuple[tuple[str, str], ...] = ()


HABITS: dict[str, Habit] = {
    # always require a subscription -> straight into the summary
    "Netflix": Habit(("www.netflix.com",), ("/browse", "/watch/81{n}", "/title/80{n}", "/search"),
                     recent=0.6, earlier=0.6, last_used=1, extra=(("www.netflix.com", "/YourAccount"),)),
    "HBO Max": Habit(("play.hbomax.com",), ("/", "/video/watch/{n}", "/show/{n}"),
                     recent=0.25, earlier=0.2, last_used=4),
    "Disney+": Habit(("www.disneyplus.com",), ("/pl-pl/home", "/pl-pl/play/{n}", "/pl-pl/browse/series/{n}"),
                     recent=0.04, earlier=0.35, last_used=41),
    "Tidal": Habit(("listen.tidal.com",), ("/", "/album/{n}", "/my-collection/tracks"),
                   recent=0.02, earlier=0.08, last_used=63),
    # also work for free -> "do you pay for them?" checklist
    "Spotify": Habit(("open.spotify.com",), ("/", "/playlist/37i9{n}", "/album/{n}", "/search"),
                     recent=0.85, earlier=0.85, last_used=0,
                     extra=(("www.spotify.com", "/account/subscription/"),)),
    "YouTube": Habit(("www.youtube.com",), ("/", "/watch", "/results", "/shorts/{n}"),
                     recent=0.8, earlier=0.8, last_used=0, extra=(("www.youtube.com", "/paid_memberships"),)),
    "Apple Music": Habit(("music.apple.com",), ("/browse", "/album/{n}", "/library/recently-added"),
                         recent=0.06, earlier=0.12, last_used=26),
    "Allegro": Habit(("allegro.pl",), ("/", "/offer/{n}", "/listing", "/my-allegro/purchases"),
                     recent=0.18, earlier=0.15, last_used=3),
}

# Single visits (1-2) - detection skips them as rare.
RARE = (
    ("en.wikipedia.org", "/wiki/Subscription_business_model"), ("en.wikipedia.org", "/wiki/Streaming_media"),
    ("www.google.com", "/search"), ("www.pkp.pl", "/"), ("www.gov.pl", "/web/gov/trusted-profile"),
    ("www.imdb.com", "/title/tt{n}"), ("www.ceneo.pl", "/{n}"),
)


def _path(template: str, rng: random.Random) -> str:
    return template.replace("{n}", str(rng.randint(10_000_000, 99_999_999)))


def _moment(now: datetime, days_ago: int, rng: random.Random) -> datetime:
    """A moment `days_ago` days back (up to 15 h earlier) - the number of days since last use comes out exact."""
    return now - timedelta(days=days_ago, minutes=rng.randint(1, 900))


def history_visits(now: datetime | None = None) -> list[Visit]:
    """Visits from the last 180 days, counted from `now` (default: now). Same date -> same visits."""
    now = (now or datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    rng = random.Random(SEED)
    visits: list[Visit] = []

    def add(host: str, path: str, days_ago: int) -> None:
        visits.append(Visit(host=host, path=_path(path, rng), ts=_moment(now, days_ago, rng), browser=BROWSER))

    for habit in HABITS.values():
        for days_ago in range(habit.last_used, 181):
            chance = habit.recent if days_ago <= 90 else habit.earlier
            if days_ago != habit.last_used and rng.random() >= chance:
                continue
            for _ in range(rng.randint(1, 4)):
                add(rng.choice(habit.hosts), rng.choice(habit.paths), days_ago)
        for host, path in habit.extra:
            add(host, path, habit.last_used + 12)
    for number, (host, path) in enumerate(RARE):
        add(host, path, 5 + number * 9)
    visits.sort(key=lambda v: v.ts)
    return visits


def _service(service_id: str):
    return next(s for s in load_catalog() if s.id == service_id)


def _from_statement(price: str, payments: str, service_id: str | None = None, plan: str | None = None,
                    name: str | None = None) -> Subscription:
    service = _service(service_id) if service_id else None
    return Subscription(
        name=name or service.name,
        price=Decimal(price),
        period="monthly",
        plan=plan,
        contract=service.contract if service else "monthly",
        service_id=service_id,
        source="invoice",
        confidence=0.8,
        notes=[f"Read from file {STATEMENT.name} - payments: {payments}."],
    )


def statement_subscriptions() -> tuple[list[Subscription], list[str]]:
    """Result of reading the statement (instead of the vision model) - consistent with the PDF content. Returns (items, notes)."""
    found = [
        _from_statement("67.00", "03.09, 03.10, 03.11.2026", "netflix", plan="Premium"),
        _from_statement("37.99", "07.09, 07.10, 07.11.2026", "spotify"),
        _from_statement("23.99", "25.10, 25.11.2026", name="Spotify (second account)"),
        _from_statement("37.99", "09.09, 09.10, 09.11.2026", "disney_plus", plan="Standard"),
        _from_statement("44.99", "12.09 (refunded 13.09), 12.10, 12.11.2026", "hbo_max"),
        _from_statement("29.99", "14.09, 14.10, 14.11.2026", "tidal", plan="Individual"),
        _from_statement("21.99", "18.09, 18.10, 18.11.2026", "apple", plan="Apple Music"),
        _from_statement("29.99", "22.09, 22.10, 22.11.2026 (twice)", "youtube_premium", plan="Individual"),
    ]
    warnings = [
        "HBO Max: 44.99 PLN in November instead of 39.99 PLN - the price went up. The September payment was refunded "
        "13.09 (correction).",
        "YouTube Premium: two charges of 29.99 PLN on 2026-11-22 - check that it is not a double payment.",
        "Spotify: two different payment references (P2A9F4C1D7 - 37.99 PLN; since 25.10 also P3K7B2E8A0 - 23.99 PLN) - "
        "looks like a second account.",
        "Fixed charges that are not service subscriptions were skipped: rent, electricity (PGE) and the phone plan "
        "(Orange). Add them manually if you want.",
    ]
    return found, warnings


def manual_rows() -> list[Subscription]:
    """Rows prefilled in the "Add subscriptions manually" dialog: yearly charges - they are not on the statement
    from the last 3 months."""
    return [
        Subscription(name="Microsoft 365", plan="Personal - yearly", price=Decimal("429.99"), period="yearly"),
        Subscription(name="Duolingo Super", plan="Super yearly", price=Decimal("349.00"), period="yearly"),
        Subscription(name="NordVPN", plan="Basic yearly", price=Decimal("199.00"), period="yearly"),
    ]


def statement_pages(width: int = 1100) -> list[Path]:
    """Statement pages as JPG in cache/demo (preview in the upload card). Empty list when rendering fails."""
    try:
        import pypdfium2 as pdfium

        folder = paths.cache_dir("demo")
        document = pdfium.PdfDocument(str(STATEMENT))
        try:
            pages = []
            for index in range(len(document)):
                target = folder / f"statement_page_{index + 1}_{width}.jpg"
                if not target.is_file():
                    page = document[index]
                    image = page.render(scale=width / page.get_width()).to_pil().convert("RGB")
                    image.save(target, "JPEG", quality=85)
                pages.append(target)
            return pages
        finally:
            document.close()
    except Exception:
        return []
