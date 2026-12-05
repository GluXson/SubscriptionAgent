"""Wykrywanie subskrypcji w statystykach uzycia.

Kolejnosc (od najpewniejszego):
1. Katalog: strona wymaga subskrypcji (np. Netflix)            -> od razu do zestawienia,
2. Katalog: strona dziala tez za darmo (YouTube, Allegro Smart!) -> pytanie do uzytkownika,
3. Czesto odwiedzane spoza katalogu -> model ocenia: platna usluga (pytanie), sklep z platnym
   programem (pytanie o PROGRAM, np. "Allegro Smart!"), zwykla strona (pomijana), nie wiem
   (pytanie tylko przy sladach abonamentu w adresach: abonament, premium, membership...),
4. Reszta -> pomijana. Bez modelu - jak "nie wiem".
Same strony konta, koszyka czy platnosci w sklepie nie wystarczaja do pytania.
"""

from __future__ import annotations

from pydantic import BaseModel

from core.catalog import find_by_host
from core.models import Candidate, Detection, DomainUsage, Subscription, UsageSummary
from core.settings import get_settings
from llm.tasks.classify_domains import ClassifyDomains, ClassifyDomainsInput, DomainInfo
from tools.hooks.progress import report

NAME = "detect_subscriptions"
LABEL = "Wykrywanie subskrypcji"
CRITICAL = True
CACHEABLE = True
USES_LLM = True


class Input(BaseModel):
    usage: list[DomainUsage]
    max_llm: int | None = None
    min_visits_unknown: int | None = None
    max_questions: int | None = None


Output = Detection


def run(inp: Input) -> Detection:
    settings = get_settings().detection
    max_llm = inp.max_llm if inp.max_llm is not None else settings.max_llm_classifications
    min_visits = inp.min_visits_unknown if inp.min_visits_unknown is not None else settings.min_visits_unknown
    max_questions = inp.max_questions if inp.max_questions is not None else settings.max_questions

    result = Detection()
    unknown: list[DomainUsage] = []
    seen_services: set[str] = set()

    for usage in inp.usage:
        service = find_by_host(usage.key) or next(filter(None, map(find_by_host, usage.hosts)), None)
        summary = UsageSummary.from_usage(usage)

        if service is None:
            if not usage.rare and usage.visits >= min_visits:
                unknown.append(usage)
            else:
                result.ignored += 1
            continue

        if service.id in seen_services:
            continue
        seen_services.add(service.id)

        if service.requires_subscription:
            result.confirmed.append(Subscription(
                name=service.name,
                price=None,
                contract=service.contract,
                service_id=service.id,
                site=usage.key,
                source="history",
                confidence=0.7,
                usage=summary,
                notes=["Wykryta w historii – uzupełnij plan i kwotę."],
            ))
        elif not usage.rare:
            reason = f"{usage.key} działa też bez abonamentu – czy płacisz za {service.name}?"
            if subscription_evidence(usage):
                reason += " Odwiedzałeś strony abonamentu."
            result.uncertain.append(Candidate(
                key=usage.key, name=service.name, reason=reason,
                service_id=service.id, contract=service.contract, plans=service.plans,
                visits=usage.visits, usage=summary,
            ))
        else:
            result.ignored += 1

    unknown.sort(key=lambda u: (bool(subscription_evidence(u)), u.visits), reverse=True)
    if len(unknown) > max_llm:
        result.ignored += len(unknown) - max_llm
        result.notes.append(f"Pominięto {len(unknown) - max_llm} rzadziej odwiedzanych domen.")
        unknown = unknown[:max_llm]
    if unknown:
        report(f"Sprawdzam {len(unknown)} nieznanych stron…", NAME)
        answer = ClassifyDomains().run(ClassifyDomainsInput(domains=[
            DomainInfo(domain=u.key, visits=u.visits, active_days=u.active_days, billing_paths=u.billing_paths,
                       sample_paths=u.sample_paths[:8])
            for u in unknown
        ]))
        verdicts = {v.domain: v for v in answer.value.domains} if answer.value else {}
        if answer.source == "llm":
            result.llm_classified = len(verdicts)
        for usage in unknown:
            verdict = verdicts.get(usage.key)
            kind = verdict.kind if verdict else "unknown"
            evidence = subscription_evidence(usage)
            if kind == "subscription":
                reason = "Model: płatna usługa w abonamencie"
            elif kind == "program":
                reason = f"{usage.key} ma płatny program – czy z niego korzystasz?"
            elif kind == "unknown" and evidence:
                reason = "Odwiedzałeś strony abonamentu: " + ", ".join(evidence[:3])
            else:
                result.ignored += 1
                continue
            name = verdict.service_name.strip() if verdict and kind in ("subscription", "program") else usage.key
            result.uncertain.append(Candidate(
                key=usage.key, name=name or usage.key,
                reason=reason, visits=usage.visits, usage=UsageSummary.from_usage(usage),
            ))

    result.uncertain.sort(key=lambda c: c.visits, reverse=True)
    if len(result.uncertain) > max_questions:
        dropped = len(result.uncertain) - max_questions
        result.uncertain = result.uncertain[:max_questions]
        result.notes.append(f"Pokazano {max_questions} najczęściej odwiedzanych niepewnych stron (pominięto {dropped}).")
    return result


def subscription_evidence(usage: DomainUsage) -> list[str]:
    """Sciezki swiadczace o abonamencie (nie wystarcza samo "konto" czy "koszyk")."""
    return usage.subscription_paths
