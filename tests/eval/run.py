"""Ocena modeli na prawdziwych danych: odczyt faktur i zrzutow, rozpoznawanie domen, dublujace sie uslugi,
poprawki tekstem, cele oszczedzania i uzasadnienia. Wynik: tabela w logs/eval/raport_<czas>.md (+ .json).

Uzycie (Ollama musi dzialac albo --start uruchomi wlasna z runtime/ i pobierze modele):
    python -m tests.eval.run --models qwen3.5:4b,gemma4:e4b --start
    python -m tests.eval.run --models none            # sam tryb bez modelu (reguly) - punkt odniesienia
    python -m tests.eval.run --models qwen3.5:4b --base-url http://127.0.0.1:11434 --only documents
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from core.models import Preferences, Subscription, UsageSummary
from core.paths import paths
from core.registry import tools
from core.settings import get_settings
from core.textutil import fold
from llm import client as llm_client
from tests.eval import cases

DATA = Path(__file__).parent / "data"


def dec(value) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"))


def score_documents(log: list[str]) -> dict:
    found = expected = correct = periods = period_total = extra = 0
    for name, wanted in cases.DOCUMENTS:
        started = time.perf_counter()
        out = tools.call("invoice_reader", path=str(DATA / name))
        took = time.perf_counter() - started
        got = list(out.subscriptions)
        hits = []
        for service, amount, currency, period in wanted:
            match = next((s for s in got if dec(s.price) == dec(amount) and s.currency == currency
                          and fold(service) in fold(s.name)), None)
            if match is None:
                match = next((s for s in got if dec(s.price) == dec(amount) and s.currency == currency), None)
            expected += 1
            if match is not None:
                found += 1
                correct += fold(service) in fold(match.name)
                got.remove(match)
                if period is not None:
                    period_total += 1
                    periods += match.period == period
                hits.append(f"{match.name} {match.price} {match.currency} {match.period}")
            else:
                if period is not None:
                    period_total += 1
                hits.append(f"BRAK {service} {amount}")
        extra += len(got)
        log.append(f"- {name} ({took:.1f} s, metoda {out.method}): " + "; ".join(hits)
                   + (f"; NADMIAROWE: {', '.join(f'{s.name} {s.price}' for s in got)}" if got else ""))
    return {"kwoty": f"{found}/{expected}", "nazwy": f"{correct}/{expected}", "okresy": f"{periods}/{period_total}",
            "nadmiarowe": extra, "_score": (found + correct + periods) / (2 * expected + period_total) - 0.05 * extra}


def score_domains(log: list[str]) -> dict:
    from llm.tasks.classify_domains import ClassifyDomains, ClassifyDomainsInput, DomainInfo

    result = ClassifyDomains().run(ClassifyDomainsInput(domains=[
        DomainInfo(domain=d, visits=40, active_days=12, billing_paths=["/account"]) for d, _ in cases.DOMAINS]))
    verdicts = {v.domain: v.kind for v in (result.value.domains if result.value else [])}
    good = sum(verdicts.get(d) == want for d, want in cases.DOMAINS)
    wrong = sum(verdicts.get(d) not in (want, "unknown") for d, want in cases.DOMAINS)
    log.append("- domeny: " + ", ".join(f"{d}={verdicts.get(d, '?')}" for d, _ in cases.DOMAINS))
    return {"trafne": f"{good}/{len(cases.DOMAINS)}", "bledne": wrong, "zrodlo": result.source,
            "_score": (good - wrong) / len(cases.DOMAINS)}


def score_overlaps(log: list[str]) -> dict:
    from tools.scripts.service_overlaps import forget

    tp = fp = fn = 0
    for names, groups in cases.OVERLAPS:
        forget()
        out = tools.call("service_overlaps", subscriptions=[Subscription(name=n, price=Decimal(10)) for n in names])
        predicted = {frozenset((a, b)) for g in out.groups for a in g.members for b in g.members if a < b}
        wanted = {frozenset((a, b)) for g in groups for a in g for b in g if a < b}
        tp, fp, fn = tp + len(predicted & wanted), fp + len(predicted - wanted), fn + len(wanted - predicted)
        log.append(f"- {', '.join(names)} -> " + ("; ".join(f"{g.need}: {', '.join(g.members)}" for g in out.groups)
                                                  or "brak grup") + f" ({out.source})")
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precyzja": f"{precision:.2f}", "pelnosc": f"{recall:.2f}", "F1": f"{f1:.2f}", "_score": f1}


def score_corrections(log: list[str]) -> dict:
    base = [Subscription(name=n, price=Decimal(p), period=per) for n, p, per in cases.LIST]
    good = 0
    for text, wanted in cases.CORRECTIONS:
        out = tools.call("apply_corrections", subscriptions=base, text=text)
        got = {s.name: (str(dec(s.price)), s.period) for s in out.subscriptions}
        expected = {fold(n): (str(dec(p)), per) for n, (p, per) in wanted.items()}
        actual = {fold(n): v for n, v in got.items()}
        ok = actual == expected
        good += ok
        log.append(f"- „{text}” -> {'OK' if ok else 'ZLE'} ({out.source}): {got}")
    return {"poprawne": f"{good}/{len(cases.CORRECTIONS)}", "_score": good / len(cases.CORRECTIONS)}


def score_preferences(log: list[str]) -> dict:
    names = [n for n, _, _ in cases.LIST]
    good = 0
    for text, wanted in cases.PREFERENCES:
        prefs = tools.call("parse_preferences", text=text, subscriptions=names).preferences
        checks = []
        for key, value in wanted.items():
            if key == "keep":
                checks.append(set(value) <= set(prefs.keep))
            elif key == "avoid_penalties":
                checks.append(prefs.avoid_penalties is value)
            else:
                checks.append(prefs.answers.get(key) == value)
        ok = all(checks)
        good += ok
        log.append(f"- „{text}” -> {'OK' if ok else 'ZLE'}: suwaki={prefs.answers}, kary={prefs.avoid_penalties}, "
                   f"zostaw={prefs.keep}")
    return {"poprawne": f"{good}/{len(cases.PREFERENCES)}", "_score": good / len(cases.PREFERENCES)}


def score_texts(log: list[str]) -> dict:
    """Uzasadnienie, streszczenie celu i kafelki: ile tekstow modelu przeszlo walidacje (reszta = szablon)."""
    def usage(days: int, active: int) -> UsageSummary:
        return UsageSummary(days_since_last_use=days, active_days_90=active)

    subs = [Subscription(name="Netflix", price=Decimal(49), usage=usage(1, 25)),
            Subscription(name="HBO Max", price=Decimal("39.99"), usage=usage(170, 0)),
            Subscription(name="Spotify", price=Decimal("26.99"), usage=usage(0, 60)),
            Subscription(name="Tidal", price=Decimal("29.99"), usage=usage(186, 0))]
    prefs = Preferences(avoid_penalties=True)
    items = tools.call("scoring", subscriptions=subs, preferences=prefs).items
    selections = tools.call("solver", items=items, preferences=prefs).selections
    variants = tools.call("variants", selections=selections, preferences=prefs).variants
    explained = tools.call("explain", variants=variants, items=items, preferences=prefs).variants
    summary = tools.call("summarize_preferences", preferences=prefs)
    goals = tools.call("goal_suggestions", subscriptions=subs)
    questions = tools.call("preference_questions", subscriptions=subs, goal="jedna platforma do muzyki")
    log.append("- decyzja (zrównoważony): " + "; ".join(f"{d.action} {d.name}: {d.reason}"
                                                       for d in selections[0].decisions))
    log.append(f"- suwaki ({questions.source}): " + ", ".join(q.key for q in questions.questions))
    llm_texts = (sum(v.explanation_source == "llm" for v in explained) + (summary.source == "llm")
                 + (goals.source == "llm") + (questions.source == "llm"))
    total = len(explained) + 3
    log.append(f"- uzasadnienie ({explained[0].explanation_source}): {explained[0].explanation}")
    log.append(f"- streszczenie celu ({summary.source}): {summary.text}")
    log.append(f"- kafelki ({goals.source}): " + " | ".join(t.goal for t in goals.tiles))
    return {"teksty modelu": f"{llm_texts}/{total}", "_score": llm_texts / total}


SECTIONS = {"documents": ("Faktury i zrzuty", score_documents), "domains": ("Domeny", score_domains),
            "overlaps": ("Dublujące się usługi", score_overlaps), "corrections": ("Poprawki tekstem", score_corrections),
            "preferences": ("Cele", score_preferences), "texts": ("Teksty dla użytkownika", score_texts)}


def connect(model: str, base_url: str, start: bool):
    if model == "none":
        llm_client.set_client(None)
        return None
    settings = get_settings().llm.model_copy(update={"model": model, "vision_model": model,
                                                       "cache_responses": False})
    if start:
        from llm.runtime import LocalRuntime

        runtime = LocalRuntime(settings.model_copy(update={"mode": "local", "embed_model": ""}))
        if not runtime.prepare():
            raise SystemExit(f"Nie udało się przygotować modelu {model}: {runtime.message}")
        return runtime
    from llm.client import OllamaClient

    client = OllamaClient(base_url, settings)
    client.ensure_model(model)
    llm_client.set_client(client)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", default="none", help="lista po przecinku; 'none' = bez modelu")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--start", action="store_true", help="uruchom wlasna Ollame z runtime/ i pobierz modele")
    parser.add_argument("--only", default=",".join(SECTIONS), help="sekcje po przecinku: " + ", ".join(SECTIONS))
    args = parser.parse_args()

    tools.discover()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_dir = paths.logs / "eval"
    report_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}
    lines = [f"# Ocena modeli – {datetime.now():%Y-%m-%d %H:%M}", ""]
    for model in [m.strip() for m in args.models.split(",") if m.strip()]:
        runtime = connect(model, args.base_url, args.start)
        lines += [f"## {model}", ""]
        results[model] = {}
        with tempfile.TemporaryDirectory() as tmp, paths.sandbox(Path(tmp)):
            for key in [k.strip() for k in args.only.split(",") if k.strip()]:
                title, scorer = SECTIONS[key]
                log: list[str] = []
                started = time.perf_counter()
                try:
                    score = scorer(log)
                except Exception as error:
                    score = {"blad": f"{type(error).__name__}: {error}", "_score": 0.0}
                score["czas_s"] = round(time.perf_counter() - started, 1)
                results[model][key] = score
                print(f"[{model}] {title}: " + ", ".join(f"{k}={v}" for k, v in score.items() if not k.startswith("_")),
                      flush=True)
                lines += [f"### {title}", "", ", ".join(f"{k}: {v}" for k, v in score.items() if not k.startswith("_")),
                          "", *log, ""]
        if runtime is not None:
            runtime.stop()
    keys = [k.strip() for k in args.only.split(",") if k.strip()]
    table = ["| model | " + " | ".join(SECTIONS[k][0] for k in keys) + " | razem |",
             "|---" * (len(keys) + 2) + "|"]
    for model, scores in results.items():
        values = [scores[k]["_score"] for k in keys]
        table.append(f"| {model} | " + " | ".join(f"{v:.2f}" for v in values) + f" | {sum(values) / len(values):.2f} |")
    lines[2:2] = [*table, ""]
    (report_dir / f"raport_{stamp}.md").write_text("\n".join(lines), encoding="utf-8")
    (report_dir / f"raport_{stamp}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str),
                                                     encoding="utf-8")
    print("\n".join(table))
    print(f"Raport: {report_dir / f'raport_{stamp}.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
