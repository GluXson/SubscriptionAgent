"""Detecting subscriptions in usage statistics.

Order (from the most certain):
1. Catalog: the site requires a subscription (e.g. Netflix)            -> straight to the summary,
2. Catalog: the site also works for free (YouTube, Allegro Smart!) -> a question to the user,
3. Frequently visited sites outside the catalog -> the pipeline model judges, with RAG: every domain carries the most
   similar known services retrieved from the catalog (core/rag.similar_services) as reference; paid service (question), shop with a paid
   programme (a question about the PROGRAMME, e.g. "Allegro Smart!"), ordinary site (skipped), don't know
   (a question only with traces of a plan in the URLs: subscription, premium, membership...),
4. The rest -> skipped. Without the model - as "don't know".
Account, basket or payment pages of a shop alone are not enough for a question.
"""

from __future__ import annotations

from pydantic import BaseModel

from core.catalog import find_by_host
from core.rag import similar_services
from core.models import Candidate, Detection, DomainUsage, Subscription, UsageSummary
from core.settings import get_settings
from llm.tasks.classify_domains import ClassifyDomains, ClassifyDomainsInput, DomainInfo
from tools.hooks.progress import report

NAME = "detect_subscriptions"
LABEL = "Subscription detection"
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
                notes=["Detected in history - fill in the plan and amount."],
            ))
        elif not usage.rare:
            reason = f"{usage.key} also works without a plan - do you pay for {service.name}?"
            if subscription_evidence(usage):
                reason += " You visited the plan pages."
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
        result.notes.append(f"Skipped {len(unknown) - max_llm} less frequently visited domains.")
        unknown = unknown[:max_llm]
    if unknown:
        report(f"Checking {len(unknown)} unknown sites…", NAME)
        answer = ClassifyDomains().run(ClassifyDomainsInput(domains=[
            DomainInfo(domain=u.key, visits=u.visits, active_days=u.active_days, billing_paths=u.billing_paths,
                       sample_paths=u.sample_paths[:8],
                       similar_known=similar_services(f"{u.key} " + " ".join(u.sample_paths[:5])))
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
                reason = "Model: paid subscription service"
            elif kind == "program":
                reason = f"{usage.key} has a paid programme - do you use it?"
            elif kind == "unknown" and evidence:
                reason = "You visited the plan pages: " + ", ".join(evidence[:3])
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
        result.notes.append(f"Showing the {max_questions} most visited uncertain sites (skipped {dropped}).")
    return result


def subscription_evidence(usage: DomainUsage) -> list[str]:
    """Paths that indicate a plan ("account" or "basket" alone is not enough)."""
    return usage.subscription_paths
