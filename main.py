"""SubscriptionAgent - punkt wejscia.

main() uruchamia mechanizmy po kolei:
    1. selfcheck (test kazdego toola),
    2. Ollama i modele - sprawdz, a jesli brak: pobierz (ekran "Przygotowanie" z paskiem postepu),
    3. ekran Start / Demo, potem rozmowa.
pipeline() to caly przebieg rozmowy, etap po etapie. Zna tylko `tools` i `chat`;
model jezykowy jest uzywany wylacznie wewnatrz tooli. Wersja demo (przycisk "Demo") podmienia tylko
zrodla danych - historie, pliki i reczne wpisy (demo/data.py); dalsze etapy sa te same.

Okno natywne NiceGUI startuje metoda "spawn" i wykonuje ten plik jako __mp_main__ -
wtedy ustawiana jest tylko ikona okna i paska zadan (Windows).
"""

from __future__ import annotations

import argparse
import os
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from core.paths import paths

if __name__ == "__mp_main__":
    from ui.window_icon import fix_window_icon_in_this_process

    fix_window_icon_in_this_process()

if TYPE_CHECKING:
    from core.storage import Storage
    from llm.runtime import LocalRuntime
    from ui.chat import Chat


@dataclass
class AppContext:
    runtime: LocalRuntime
    storage: Storage
    title: str
    disabled: dict[str, str] = field(default_factory=dict)


def visits_text(count: int) -> str:
    """1 wizyta, 3 wizyty, 5 wizyt, 22 wizyty, 1 234 wizyt."""
    number = f"{count:,}".replace(",", " ")
    if count == 1:
        return "1 wizyta"
    if count % 10 in (2, 3, 4) and count % 100 not in (12, 13, 14):
        return f"{number} wizyty"
    return f"{number} wizyt"


async def collect_history(chat: Chat, ctx: AppContext) -> list:
    """Historia przegladarek. Najpierw lista przegladarek z eksportem przez rozszerzenie (Brave, Edge,
    Vivaldi; domyslna podpisana i zaznaczona). Odczyt plikow bazy jest metoda zapasowa - na zyczenie
    albo gdy zadna z tych przegladarek nie jest zainstalowana."""
    from core.registry import tools
    from tools.scripts.history_export import installed_browsers

    options = installed_browsers() if tools.enabled("history_export") else []
    if options:
        chat.say("Najpierw przejrzę historię przeglądarki, żeby znaleźć serwisy, za które płacisz.")
        visits = await export_history(chat, options)
        if visits is not None:
            return (await tools.acall("usage_stats", visits=visits)).domains if visits else []
    return await read_history_files(chat, ask_first=not options)


async def export_history(chat: Chat, options: list) -> list | None:
    """Eksport przez rozszerzenie. Zwraca wizyty, [] (pominieto) albo None (uzytkownik wybral odczyt plikow)."""
    from core.registry import tools
    from core.settings import get_settings
    from tools.scripts.history_export import cancel, running_pids

    while True:
        action, name = await chat.choose_browser(options)
        if action == "skip":
            return []
        if action == "files":
            return None
        option = next(o for o in options if o.name == name)
        if running_pids(option.process):
            if await chat.choose(
                f"{name} jest uruchomiony. Żeby wczytać exporter, muszę go zamknąć i otworzyć ponownie. "
                "Otwarte karty wrócą, jeśli w ustawieniach przeglądarki masz „Kontynuuj tam, gdzie skończyłem”.",
                {"close": f"Zamknij {name} i kontynuuj", "back": "Wróć do listy"},
            ) == "back":
                continue
            await tools.acall("close_browsers", pids=running_pids(option.process))
            if running_pids(option.process):
                chat.notice(f"Nie udało się zamknąć: {name}. Zamknij go ręcznie i spróbuj ponownie.", "warning")
                continue
        try:
            result, cancelled = await chat.wait_or_cancel(
                f"Otwieram {name}. W nowej karcie kliknij **Zezwól i wyślij** – historia wróci do aplikacji.",
                tools.acall("history_export", browser=name, exe=option.exe), cancel)
        except Exception as error:
            chat.notice(f"Eksport z {name} nie zadziałał: {error}", "error")
            continue
        if cancelled:
            continue
        if result.received:
            chat.say(f"Odczytałem historię:\n\n- {name}: {visits_text(len(result.visits))}")
            if not result.visits:
                chat.notice(f"Odczytano historię, ale w ostatnich {get_settings().history.since_days} dniach "
                            "brak wizyt.", "warning")
            return result.visits
        chat.notice(result.error or f"Nie udało się pobrać historii z {name}.", "warning")


async def read_history_files(chat: Chat, ask_first: bool = True) -> list:
    """Metoda zapasowa: odczyt plikow bazy (dziala tez przy otwartej przegladarce). Plik zablokowany -
    wskazanie procesu przez Restart Manager i zamkniecie go za zgoda. Raport w logs/history_report.txt."""
    from core.registry import tools
    from tools.scripts.browser_history import outcome, report_text

    if ask_first and await chat.choose(
        "Najpierw przejrzę historię przeglądarek, żeby znaleźć serwisy, za które płacisz. Odczytam historię "
        "także przy otwartej przeglądarce. Zamknięcie będzie potrzebne tylko, jeśli plik będzie zablokowany.",
        {"read": "Odczytaj historię", "skip": "Pomiń historię"},
    ) == "skip":
        return []

    attempt = 0
    while True:
        attempt += 1
        history = await tools.acall("browser_history")
        result = outcome(history)
        shown = [s for s in result.good if s.visits or not s.foreign]
        if shown:
            chat.say("Odczytałem historię:\n\n" + "\n".join(
                f"- {s.browser}: {visits_text(s.visits)}" + (f" (pominięto uszkodzonych: {s.skipped})" if s.skipped else "")
                for s in shown))

        if result.locked and attempt <= 3:
            locked = result.locked
            pids = sorted({pid for s in locked for pid in s.locked_pids})
            from tools.scripts.running_browsers import PROCESSES

            owners = sorted({PROCESSES.get(name.lower().removesuffix(".exe"), name.removesuffix(".exe"))
                             for s in locked for name in s.locked_by})
            running = [] if pids else (await tools.acall("running_browsers")).running
            who = ", ".join(owners or running) or "przeglądarka"
            action = await chat.choose(
                f"Nie mogę odczytać historii: **{', '.join(s.browser for s in locked)}**. Plik trzyma otwarty "
                f"**{who}** (działa także w tle, po zamknięciu okien). Mogę go zamknąć – otwarte karty przeglądarka "
                "przywróci przy następnym uruchomieniu.",
                {"close": f"Zamknij {who} i spróbuj ponownie", "continue": "Kontynuuj bez nich"},
            )
            if action == "close":
                closed = await tools.acall("close_browsers", pids=pids, browsers=None if pids else (running or None))
                if closed.still_running:
                    chat.notice("Nadal działa: " + ", ".join(closed.still_running) + ". Spróbuję mimo to.", "warning")
                continue

        if result.state == "none":
            chat.say("Nie znaleziono historii żadnej przeglądarki na tym komputerze.")
        elif result.state in ("failed", "partial"):
            running = (await tools.acall("running_browsers")).running if tools.enabled("running_browsers") else None
            names = ", ".join(s.browser for s in result.failed)
            summary = (f"Nie udało się odczytać części historii: {names}." if result.state == "partial" else
                       "Nie udało się odczytać historii przeglądarek.")
            chat.details(summary, "Szczegóły (możesz je skopiować i przesłać)", report_text(history, running))
            if result.state == "failed" and attempt <= 3:
                if await chat.choose("Co robimy?", {"retry": "Spróbuj ponownie",
                                                    "skip": "Kontynuuj bez historii"}) == "retry":
                    continue
        if result.good and not history.visits:
            chat.notice(f"Odczytano bazy, ale w ostatnich {history.since_days} dniach brak wizyt.", "warning")
        break

    if not history.visits:
        return []
    return (await tools.acall("usage_stats", visits=history.visits)).domains


async def demo_history(chat: Chat) -> list:
    """Wersja demo: zamiast historii przegladarki przykladowe wizyty (mock). Dalej te same toole."""
    import asyncio

    from core.registry import tools
    from demo import data

    await chat.choose(
        "Najpierw przejrzę historię przeglądarki, żeby znaleźć serwisy, za które płacisz. W wersji demo pobiorę "
        "przykładowe dane – Twoja przeglądarka nie jest zamykana ani odczytywana.",
        {"mock": "Tak, pobierz dane (mock)"},
    )
    chat.status("Pobieram przykładowe dane historii…")
    visits = await asyncio.to_thread(data.history_visits)
    await asyncio.sleep(1)
    chat.status(None)
    chat.say(f"Odczytałem historię:\n\n- {data.BROWSER}: {visits_text(len(visits))}")
    return (await tools.acall("usage_stats", visits=visits)).domains


async def demo_files(chat: Chat) -> tuple[list, list[str]]:
    """Wersja demo: przykladowy wyciag z banku (skan PDF) i gotowy wynik jego odczytu (mock)."""
    import asyncio

    from demo import data

    await chat.choose(
        "Masz faktury PDF, zdjęcia lub zrzuty ekranu (np. z telefonu albo Messengera) z płatnościami za subskrypcje?",
        {"upload": "Tak, wgram pliki (mock)"},
    )
    pages = await asyncio.to_thread(data.statement_pages)
    files = await chat.demo_upload(data.STATEMENT.name, pages)
    for page in range(1, data.STATEMENT_PAGES + 1):
        chat.status(f"Odczytuję plik 1/{len(files)}: {files[0]} – strona {page}/{data.STATEMENT_PAGES}",
                    page / data.STATEMENT_PAGES)
        await asyncio.sleep(0.8)
    chat.status(None)
    found, warnings = data.statement_subscriptions()
    chat.say(f"Z plików odczytałem subskrypcji: **{len(found)}**.")
    return found, warnings


async def collect_subscriptions(chat: Chat, ctx: AppContext, session: str, demo: bool = False) -> list:
    """Zbieranie: historia -> pliki (PDF/zdjecia) -> recznie (osobne okno) -> zestawienie z edycja.
    demo: historia i pliki sa przykladowe (mock), a okno recznego dodawania ma wpisane wiersze."""
    from core.registry import tools

    subscriptions = []

    usage = await (demo_history(chat) if demo else collect_history(chat, ctx))
    if usage:
        detection = await tools.acall("detect_subscriptions", usage=usage)
        subscriptions = list(detection.confirmed)
        chat.say("W historii widzę: **" + ", ".join(s.name for s in subscriptions) + "**." if subscriptions
                 else "W historii nie znalazłem serwisów, które zawsze wymagają subskrypcji.")
        if detection.uncertain:
            subscriptions += await chat.checklist(detection.uncertain)
        for note in detection.notes:
            chat.notice(note)

    async def merge(new: list, origin: str, warnings: list[str] | None = None) -> None:
        nonlocal subscriptions
        if not new and not warnings:
            return
        merged = await tools.acall("merge_subscriptions", current=subscriptions, new=new) if new else None
        if merged is not None:
            subscriptions = merged.subscriptions
        changes = merged.changes if merged else []
        parts = []
        if merged and merged.merged:
            parts.append(f"uzupełniono {len(merged.merged)}")
        if merged and merged.added:
            parts.append(f"nowe: {len(merged.added)}")
        if warnings:
            parts.append(f"uwagi: {len(warnings)}")
        chat.changes_bar(f"{origin}: " + (", ".join(parts) or "bez zmian") + " – pokaż szczegóły", changes, warnings)

    if demo:
        found, warnings = await demo_files(chat)
        await merge(found, "Zmiany z plików", warnings)
    elif tools.enabled("invoice_reader") and await chat.choose(
        "Masz faktury PDF, zdjęcia lub zrzuty ekranu (np. z telefonu albo Messengera) z płatnościami za subskrypcje?",
        {"upload": "Tak, wgram pliki", "skip": "Nie, pomiń"},
    ) == "upload":
        files = await chat.upload_files(ctx.storage.save_upload)
        found, warnings = [], []
        for number, path in enumerate(files, start=1):
            name = path.name.split("_", 2)[-1]
            chat.status(f"Odczytuję plik {number}/{len(files)}: {name}", number / len(files))
            read = await tools.acall("invoice_reader", path=str(path))
            found += read.subscriptions
            warnings += [w if name in w else f"{name}: {w}" for w in read.warnings]
        chat.status(None)
        if files:
            chat.say(f"Z plików odczytałem subskrypcji: **{len(found)}**." if found
                     else "Nie udało się odczytać subskrypcji z plików – możesz dodać je ręcznie.")
        await merge(found, "Zmiany z plików", warnings)

    if demo:
        from demo import data

        await chat.choose("Chcesz dodać jakieś subskrypcje ręcznie?", {"manual": "Tak, dodam ręcznie"})
        await merge(await chat.manual_dialog(
            data.manual_rows(),
            note="Wersja demo: wpisałem przykładowe subskrypcje płacone raz w roku – nie ma ich na wyciągu "
                 "z ostatnich 3 miesięcy. Możesz je zmienić, usunąć albo dopisać kolejne."), "Dodane ręcznie")
    elif await chat.choose("Chcesz dodać jakieś subskrypcje ręcznie?",
                           {"manual": "Tak, dodam ręcznie", "skip": "Nie, przejdź do zestawienia"}) == "manual":
        await merge(await chat.manual_dialog(), "Dodane ręcznie")

    chat.say("Oto zestawienie. Uzupełnij brakujące kwoty i popraw, co trzeba.")
    while True:
        result = await chat.subscription_list(subscriptions)
        subscriptions = result.subscriptions
        if result.action == "next":
            break
        fixed = await tools.acall("apply_corrections", subscriptions=subscriptions, text=result.text)
        for warning in fixed.warnings:
            chat.notice(warning, "warning")
        subscriptions = fixed.subscriptions
    ctx.storage.checkpoint(session, "subscriptions", subscriptions)
    return subscriptions


async def ask_preferences(chat: Chat, subscriptions: list, previous=None, tiles=None):
    """Cel (kafelki albo wlasne slowa, bez kwot) -> zawsze 1-5 suwakow wybranych przez model -> logika rozmyta.

    Na koniec model streszcza, jak zrozumial ustawienia (bez wartosci technicznych) i prosi o potwierdzenie.
    """
    from core.models import Preferences
    from core.registry import tools

    names = [s.name for s in subscriptions]
    keep = [s.name for s in subscriptions if s.keep]
    while True:
        reply = await chat.ask(
            "Co chcesz osiągnąć? Wybierz propozycję albo napisz własnymi słowami, np. „pozbądź się tego, "
            "co się dubluje, ale bez kar” albo po prostu „porządki”.",
            placeholder="Twój cel…", tiles=[(t.title, t.goal) for t in tiles or []],
        )
        defaults = Preferences(keep=keep, answers=previous.answers if previous else {})
        parsed = await tools.acall("parse_preferences", text=reply.text, subscriptions=names, defaults=defaults)
        preferences = parsed.preferences
        chat.status("Dobieram wskaźniki…")
        questions = await tools.acall("preference_questions", subscriptions=subscriptions,
                                      preferences=preferences, goal=reply.text)
        chat.say("Ustaw na suwakach, na co mam zwracać uwagę („obojętne” niczego nie zmienia).")
        answers = await chat.sliders(questions.questions, questions.levels)
        preferences = (await tools.acall("fuzzy_preferences", answers=answers, preferences=preferences)).preferences
        if tools.enabled("summarize_preferences"):
            summary = (await tools.acall("summarize_preferences", preferences=preferences)).text
        else:
            from tools.scripts.summarize_preferences import template_summary
            summary = template_summary(preferences)
        if await chat.confirm(summary + "\n\nCzy tak ma zostać?", "Tak, analizuj", "Nie, ustawię inaczej"):
            return preferences


async def analyse(chat: Chat, subscriptions: list, preferences):
    """Regulaminy -> ocena (wartosc do ceny, uzywanie, dublowanie) -> dwa warianty -> uzasadnienie i weryfikacja."""
    from core.registry import ToolError, tools

    terms = None
    if tools.enabled("terms_rag"):
        try:
            terms = (await tools.acall("terms_rag", subscriptions=subscriptions)).terms
        except ToolError:
            terms = None

    items = (await tools.acall("scoring", subscriptions=subscriptions, preferences=preferences, terms=terms)).items
    selections = (await tools.acall("solver", items=items, preferences=preferences)).selections
    variants = await tools.acall("variants", selections=selections, preferences=preferences)
    explained = await tools.acall("explain", variants=variants.variants, items=items, preferences=preferences)
    chat.say("Mam dla Ciebie dwa warianty – zrównoważony i oszczędniejszy:")
    chat.variants(explained.variants, variants.reason)
    chat.notice("Agent tylko rekomenduje – niczego nie anuluje. Przed rezygnacją sprawdź warunki w serwisie.")
    return explained


async def pipeline(chat: Chat, ctx: AppContext) -> None:
    """Przygotowanie -> ekran Start/Demo -> rozmowa. Z wersji demo mozna zaczac demo od nowa albo przejsc
    do pelnej wersji bez przeladowania okna."""
    await chat.preparing(ctx.runtime)
    mode = await chat.start_screen(ctx.title)
    while mode:
        mode = await conversation(chat, ctx, demo=mode == "demo")


async def conversation(chat: Chat, ctx: AppContext, demo: bool = False) -> str | None:
    """Jedna rozmowa od powitania do wyniku. Zwraca tryb nastepnej rozmowy w tym samym oknie ('demo' albo
    'start') albo None, gdy strona jest przeladowywana (pelna wersja: 'Zacznij od zera')."""
    from dataclasses import replace

    from nicegui import ui

    from core import tracing
    from core.registry import tools

    chat.set_demo(demo)
    if demo:
        from core.storage import Storage

        ctx = replace(ctx, storage=Storage(paths.cache_dir("demo") / "demo.db"))  # demo nie trafia do data/
    session = ctx.storage.new_session()
    tracing.start_run(session)
    if demo:
        chat.say("Cześć! To **wersja demo** – pokażę cały przebieg na przykładowych danych (mock). Historia "
                 "przeglądarki i wyciąg z banku są zmyślone, nic nie jest odczytywane z Twojego komputera. "
                 "Zestawienie, cel, suwaki i analiza działają tak samo jak w pełnej wersji.")
    else:
        chat.say("Cześć! Pomogę Ci znaleźć Twoje subskrypcje i sprawdzić, gdzie możesz zaoszczędzić. "
                 "Wszystko dzieje się lokalnie – dane nie opuszczają komputera.")
    for name, reason in ctx.disabled.items():
        chat.notice(f"Funkcja „{tools.get(name).label}” jest wyłączona – nie przeszła testu startowego ({reason}).",
                    "warning")
    for warning in ctx.runtime.warnings:
        chat.notice(warning, "warning")

    subscriptions = await collect_subscriptions(chat, ctx, session, demo)
    chat.table(await tools.acall("report", subscriptions=subscriptions))
    tiles = []
    if tools.enabled("goal_suggestions"):
        chat.status("Przygotowuję propozycje celu…")
        tiles = (await tools.acall("goal_suggestions", subscriptions=subscriptions)).tiles

    preferences = None
    while True:
        preferences = await ask_preferences(chat, subscriptions, preferences, tiles)
        ctx.storage.checkpoint(session, "preferences", preferences)
        explained = await analyse(chat, subscriptions, preferences)
        ctx.storage.checkpoint(session, "result", explained)
        ctx.storage.finish(session)
        choice = await chat.restart_choice(demo)
        if choice == "restart":
            ui.navigate.reload()
            return None
        if choice in ("demo", "real"):
            chat.reset()
            return "demo" if choice == "demo" else "start"
        chat.say("Wracam do etapu preferencji – lista subskrypcji zostaje bez zmian.")


def diag_history() -> int:
    """Diagnostyka odczytu historii bez okna: python main.py --diag-history"""
    from core.registry import tools
    from tools.scripts.browser_history import discover_sources, report_text

    sources, searched = discover_sources()
    print(f"Znalezione bazy historii: {len(sources)}")
    for source in sources:
        print(f"  {source.browser:30} {source.path}")
    running = tools.call("running_browsers")
    out = tools.call("browser_history")
    print()
    print(report_text(out, running.running))
    if out.visits:
        top = tools.call("usage_stats", visits=out.visits).domains[:15]
        print("Najczęściej odwiedzane:", ", ".join(f"{d.key} ({d.visits})" for d in top))
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="SubscriptionAgent")
    parser.add_argument("--selfcheck-only", action="store_true", help="tylko testy tooli, bez okna")
    parser.add_argument("--skip-selfcheck", action="store_true", help="pomin testy tooli (tryb deweloperski)")
    parser.add_argument("--diag-history", action="store_true", help="diagnostyka odczytu historii przegladarek")
    parser.add_argument("--no-llm", action="store_true", help="bez modelu jezykowego (same reguly)")
    parser.add_argument("--browser", action="store_true", help="przegladarka zamiast natywnego okna")
    parser.add_argument("--headless", action="store_true", help="przegladarka, bez automatycznego otwierania")
    parser.add_argument("--port", type=int, default=None)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.no_llm:
        os.environ["SUBAGENT_LLM_MODE"] = "off"
    paths.ensure()

    from core.selfcheck import run_selfcheck

    if args.selfcheck_only or args.diag_history:
        report = run_selfcheck()
        print(report.summary(), flush=True)
        if not report.ok:
            print("Krytyczny tool nie przeszedl testu - szczegoly w logs/selfcheck.log", file=sys.stderr)
            return 2
        return diag_history() if args.diag_history else 0

    from core.settings import get_settings
    from core.storage import Storage
    from llm.runtime import LocalRuntime

    settings = get_settings()
    runtime = LocalRuntime(settings.llm, with_selfcheck=not args.skip_selfcheck)
    ctx = AppContext(runtime=runtime, storage=Storage(), title=settings.app.title)

    def selfcheck(rt: LocalRuntime) -> bool:
        if args.skip_selfcheck:
            return True
        rt.set_step("selfcheck", "active", "sprawdzanie…")
        report = run_selfcheck()
        print(report.summary(), flush=True)
        ctx.disabled = report.disabled
        if not report.ok:
            rt.fatal = "Krytyczny błąd testu narzędzi: " + ", ".join(report.critical_failed)
            rt.set_step("selfcheck", "failed", "błąd krytyczny")
            return False
        rt.set_step("selfcheck", "done", f"{len(report.passed)} narzędzi OK"
                    + (f", wyłączone: {len(report.disabled)}" if report.disabled else ""))
        return True

    runtime.start_background(before=selfcheck)

    from core.system_stats import SystemMonitor

    monitor = SystemMonitor(lambda: runtime.base_url if runtime.state.value == "ready" else "")
    monitor.start()

    from ui.app import run_app

    run_app(
        lambda chat: pipeline(chat, ctx),
        title=settings.app.title,
        settings=settings.ui,
        browser=args.browser or args.headless,
        open_browser=not args.headless,
        port=args.port,
        on_ready=lambda chat: chat.attach_runtime(runtime, monitor),
        on_shutdown=runtime.stop,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
