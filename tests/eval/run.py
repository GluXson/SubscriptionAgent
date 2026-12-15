"""Model evaluation on real data: reading invoices and screenshots, domain recognition, overlapping services,
text corrections, saving goals and explanations. Result: a table in logs/eval/report_<time>.md (+ .json).

Usage (Ollama must be running, or --start launches its own from runtime/ and downloads the models):
    python -m tests.eval.run --models qwen3.5:4b,gemma4:e4b --start
    python -m tests.eval.run --models none            # no-model mode only (rules) - the baseline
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
                hits.append(f"MISSING {service} {amount}")
        extra += len(got)
        log.append(f"- {name} ({took:.1f} s, method {out.method}): " + "; ".join(hits)
                   + (f"; EXTRA: {', '.join(f'{s.name} {s.price}' for s in got)}" if got else ""))
    return {"amounts": f"{found}/{expected}", "names": f"{correct}/{expected}", "periods": f"{periods}/{period_total}",
            "extra": extra, "_score": (found + correct + periods) / (2 * expected + period_total) - 0.05 * extra}


def score_domains(log: list[str]) -> dict:
    from llm.tasks.classify_domains import ClassifyDomains, ClassifyDomainsInput, DomainInfo

    result = ClassifyDomains().run(ClassifyDomainsInput(domains=[
        DomainInfo(domain=d, visits=40, active_days=12, billing_paths=["/account"]) for d, _ in cases.DOMAINS]))
    verdicts = {v.domain: v.kind for v in (result.value.domains if result.value else [])}
    good = sum(verdicts.get(d) == want for d, want in cases.DOMAINS)
    wrong = sum(verdicts.get(d) not in (want, "unknown") for d, want in cases.DOMAINS)
    log.append("- domains: " + ", ".join(f"{d}={verdicts.get(d, '?')}" for d, _ in cases.DOMAINS))
    return {"correct": f"{good}/{len(cases.DOMAINS)}", "wrong": wrong, "source": result.source,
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
                                                  or "no groups") + f" ({out.source})")
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": f"{precision:.2f}", "recall": f"{recall:.2f}", "F1": f"{f1:.2f}", "_score": f1}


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
        log.append(f"- \"{text}\" -> {'OK' if ok else 'WRONG'} ({out.source}): {got}")
    return {"correct": f"{good}/{len(cases.CORRECTIONS)}", "_score": good / len(cases.CORRECTIONS)}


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
        log.append(f"- \"{text}\" -> {'OK' if ok else 'WRONG'}: sliders={prefs.answers}, penalties={prefs.avoid_penalties}, "
                   f"keep={prefs.keep}")
    return {"correct": f"{good}/{len(cases.PREFERENCES)}", "_score": good / len(cases.PREFERENCES)}


def score_texts(log: list[str]) -> dict:
    """Explanation, goal summary and tiles: how many model texts passed validation (the rest = template)."""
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
    questions = tools.call("preference_questions", subscriptions=subs, goal="one platform for music")
    log.append("- decision (balanced): " + "; ".join(f"{d.action} {d.name}: {d.reason}"
                                                       for d in selections[0].decisions))
    log.append(f"- sliders ({questions.source}): " + ", ".join(q.key for q in questions.questions))
    llm_texts = (sum(v.explanation_source == "llm" for v in explained) + (summary.source == "llm")
                 + (goals.source == "llm") + (questions.source == "llm"))
    total = len(explained) + 3
    log.append(f"- explanation ({explained[0].explanation_source}): {explained[0].explanation}")
    log.append(f"- goal summary ({summary.source}): {summary.text}")
    log.append(f"- tiles ({goals.source}): " + " | ".join(t.goal for t in goals.tiles))
    return {"model texts": f"{llm_texts}/{total}", "_score": llm_texts / total}


SECTIONS = {"documents": ("Invoices and screenshots", score_documents), "domains": ("Domains", score_domains),
            "overlaps": ("Overlapping services", score_overlaps), "corrections": ("Text corrections", score_corrections),
            "preferences": ("Cele", score_preferences), "texts": ("Texts for the user", score_texts)}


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
            raise SystemExit(f"Could not prepare model {model}: {runtime.message}")
        return runtime
    from llm.client import OllamaClient

    client = OllamaClient(base_url, settings)
    client.ensure_model(model)
    llm_client.set_client(client)
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--models", default="none", help="comma-separated list; 'none' = no model")
    parser.add_argument("--base-url", default="http://127.0.0.1:11434")
    parser.add_argument("--start", action="store_true", help="start own Ollama from runtime/ and download the models")
    parser.add_argument("--only", default=",".join(SECTIONS), help="comma-separated sections: " + ", ".join(SECTIONS))
    args = parser.parse_args()

    tools.discover()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_dir = paths.logs / "eval"
    report_dir.mkdir(parents=True, exist_ok=True)
    results: dict[str, dict] = {}
    lines = [f"# Model evaluation - {datetime.now():%Y-%m-%d %H:%M}", ""]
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
                    score = {"error": f"{type(error).__name__}: {error}", "_score": 0.0}
                score["time_s"] = round(time.perf_counter() - started, 1)
                results[model][key] = score
                print(f"[{model}] {title}: " + ", ".join(f"{k}={v}" for k, v in score.items() if not k.startswith("_")),
                      flush=True)
                lines += [f"### {title}", "", ", ".join(f"{k}: {v}" for k, v in score.items() if not k.startswith("_")),
                          "", *log, ""]
        if runtime is not None:
            runtime.stop()
    keys = [k.strip() for k in args.only.split(",") if k.strip()]
    table = ["| model | " + " | ".join(SECTIONS[k][0] for k in keys) + " | total |",
             "|---" * (len(keys) + 2) + "|"]
    for model, scores in results.items():
        values = [scores[k]["_score"] for k in keys]
        table.append(f"| {model} | " + " | ".join(f"{v:.2f}" for v in values) + f" | {sum(values) / len(values):.2f} |")
    lines[2:2] = [*table, ""]
    (report_dir / f"report_{stamp}.md").write_text("\n".join(lines), encoding="utf-8")
    (report_dir / f"report_{stamp}.json").write_text(json.dumps(results, ensure_ascii=False, indent=2, default=str),
                                                     encoding="utf-8")
    print("\n".join(table))
    print(f"Report: {report_dir / f'report_{stamp}.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
