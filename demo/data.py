"""Dane przykladowe (mock) dla wersji demo. Nic nie jest czytane z komputera uzytkownika.

- Historia przegladarki: wizyty generowane wzgledem dzisiejszej daty (stale ziarno - zawsze ten sam wynik).
  Sa w niej tylko domeny z katalogu (oraz pojedyncze, rzadkie wizyty), wiec wykrywanie nie zalezy od modelu.
- Wyciag z banku: demo/wyciagi_subskrypcje_skan.pdf (skan bez warstwy tekstowej, 3 strony: wrzesien -
  listopad 2026) i gotowy wynik jego odczytu - to, co zwrocilby model wizyjny.
- Reczne dodawanie: wiersze wpisane z gory w oknie dialogowym (subskrypcje roczne, ktorych nie ma na wyciagu).

Dalsze etapy (zestawienie, cel, suwaki, analiza) dzialaja na prawdziwych toolach.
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

BROWSER = "Przeglądarka demo (mock)"
STATEMENT = Path(__file__).with_name("wyciagi_subskrypcje_skan.pdf")
STATEMENT_PAGES = 3
SEED = 2026


@dataclass(frozen=True)
class Habit:
    """Jak czesto uzytkownik demo odwiedza serwis.

    recent / earlier: szansa na aktywny dzien w ostatnich 90 dniach / w dniach 91-180 (z tego wychodzi trend),
    last_used: ile dni temu byla ostatnia wizyta, extra: (host, sciezka) odwiedzone raz, np. strona abonamentu.
    W sciezkach {n} zamienia sie na losowy numer.
    """

    hosts: tuple[str, ...]
    paths: tuple[str, ...]
    recent: float
    earlier: float
    last_used: int
    extra: tuple[tuple[str, str], ...] = ()


HABITS: dict[str, Habit] = {
    # wymagaja subskrypcji -> od razu w zestawieniu
    "Netflix": Habit(("www.netflix.com",), ("/browse", "/watch/81{n}", "/title/80{n}", "/search"),
                     recent=0.6, earlier=0.6, last_used=1, extra=(("www.netflix.com", "/YourAccount"),)),
    "HBO Max": Habit(("play.hbomax.com",), ("/", "/video/watch/{n}", "/show/{n}"),
                     recent=0.25, earlier=0.2, last_used=4),
    "Disney+": Habit(("www.disneyplus.com",), ("/pl-pl/home", "/pl-pl/play/{n}", "/pl-pl/browse/series/{n}"),
                     recent=0.04, earlier=0.35, last_used=41),
    "Tidal": Habit(("listen.tidal.com",), ("/", "/album/{n}", "/my-collection/tracks"),
                   recent=0.02, earlier=0.08, last_used=63),
    # dzialaja tez za darmo -> checklista "czy za nie placisz?"
    "Spotify": Habit(("open.spotify.com",), ("/", "/playlist/37i9{n}", "/album/{n}", "/search"),
                     recent=0.85, earlier=0.85, last_used=0,
                     extra=(("www.spotify.com", "/pl/account/subscription/"),)),
    "YouTube": Habit(("www.youtube.com",), ("/", "/watch", "/results", "/shorts/{n}"),
                     recent=0.8, earlier=0.8, last_used=0, extra=(("www.youtube.com", "/paid_memberships"),)),
    "Apple Music": Habit(("music.apple.com",), ("/pl/browse", "/pl/album/{n}", "/pl/library/recently-added"),
                         recent=0.06, earlier=0.12, last_used=26),
    "Allegro": Habit(("allegro.pl",), ("/", "/oferta/{n}", "/listing", "/moje-allegro/zakupy/kupione"),
                     recent=0.18, earlier=0.15, last_used=3),
}

# Pojedyncze wizyty (1-2) - wykrywanie pomija je jako rzadkie.
RARE = (
    ("pl.wikipedia.org", "/wiki/Subskrypcja"), ("pl.wikipedia.org", "/wiki/Abonament"),
    ("www.google.com", "/search"), ("www.pkp.pl", "/"), ("www.gov.pl", "/web/gov/zaloz-profil-zaufany"),
    ("www.filmweb.pl", "/serial/{n}"), ("www.ceneo.pl", "/{n}"),
)


def _path(template: str, rng: random.Random) -> str:
    return template.replace("{n}", str(rng.randint(10_000_000, 99_999_999)))


def _moment(now: datetime, days_ago: int, rng: random.Random) -> datetime:
    """Chwila sprzed `days_ago` dni (do 15 h wczesniej) - liczba dni od ostatniego uzycia wychodzi dokladnie."""
    return now - timedelta(days=days_ago, minutes=rng.randint(1, 900))


def history_visits(now: datetime | None = None) -> list[Visit]:
    """Wizyty z ostatnich 180 dni, liczone od `now` (domyslnie: teraz). Ta sama data -> te same wizyty."""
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
        notes=[f"Odczytane z pliku {STATEMENT.name} – płatności: {payments}."],
    )


def statement_subscriptions() -> tuple[list[Subscription], list[str]]:
    """Wynik odczytu wyciagu (zamiast modelu wizyjnego) - zgodny z zawartoscia PDF. Zwraca (pozycje, uwagi)."""
    found = [
        _from_statement("67.00", "03.09, 03.10, 03.11.2026", "netflix", plan="Premium"),
        _from_statement("37.99", "07.09, 07.10, 07.11.2026", "spotify"),
        _from_statement("23.99", "25.10, 25.11.2026", name="Spotify (drugie konto)"),
        _from_statement("37.99", "09.09, 09.10, 09.11.2026", "disney_plus", plan="Standard"),
        _from_statement("44.99", "12.09 (zwrot 13.09), 12.10, 12.11.2026", "hbo_max"),
        _from_statement("29.99", "14.09, 14.10, 14.11.2026", "tidal", plan="Individual"),
        _from_statement("21.99", "18.09, 18.10, 18.11.2026", "apple", plan="Apple Music"),
        _from_statement("29.99", "22.09, 22.10, 22.11.2026 (dwa razy)", "youtube_premium", plan="Indywidualny"),
    ]
    warnings = [
        "HBO Max: w listopadzie 44,99 zł zamiast 39,99 zł – cena wzrosła. Wrześniowa płatność została zwrócona "
        "13.09 (korekta).",
        "YouTube Premium: 22.11.2026 dwa obciążenia po 29,99 zł – sprawdź, czy to nie podwójna płatność.",
        "Spotify: dwa różne numery płatności (P2A9F4C1D7 – 37,99 zł; od 25.10 także P3K7B2E8A0 – 23,99 zł) – "
        "wygląda na drugie konto.",
        "Pominięto stałe opłaty, które nie są subskrypcjami usług: czynsz, prąd (PGE) i abonament telefoniczny "
        "(Orange). Jeśli chcesz, dodaj je ręcznie.",
    ]
    return found, warnings


def manual_rows() -> list[Subscription]:
    """Wiersze wpisane z gory w oknie "Dodaj subskrypcje recznie": oplaty roczne - nie ma ich na wyciagu
    z ostatnich 3 miesiecy."""
    return [
        Subscription(name="Microsoft 365", plan="Personal – roczny", price=Decimal("429.99"), period="yearly"),
        Subscription(name="Duolingo Super", plan="Super roczny", price=Decimal("349.00"), period="yearly"),
        Subscription(name="NordVPN", plan="Basic roczny", price=Decimal("199.00"), period="yearly"),
    ]


def statement_pages(width: int = 1100) -> list[Path]:
    """Strony wyciagu jako JPG w cache/demo (podglad w karcie wgrywania). Pusta lista, gdy render sie nie uda."""
    try:
        import pypdfium2 as pdfium

        folder = paths.cache_dir("demo")
        document = pdfium.PdfDocument(str(STATEMENT))
        try:
            pages = []
            for index in range(len(document)):
                target = folder / f"wyciag_strona_{index + 1}_{width}.jpg"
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
