"""Deterministic question analysis used by the offline policy and as the no-model path of the graph.

It finds: the intent (terms / cost / usage / overlap / list / future / unknown), the terms aspect
(notice, penalty, refund, renewal, cancel_method), known subscriptions mentioned and unknown service-like names.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from core.textutil import fold

# aspect -> (question triggers, words a supporting sentence must contain - at least one)
ASPECTS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "penalty": (("penalt", "fee", "early termination", "terminate early", "terminating early", "cancel early",
                 "cancelling early", "canceling early", "charge for cancel"),
                ("penalt", "fee")),
    "refund": (("refund", "money back", "reimburs"), ("refund", "reimburs")),
    "notice": (("notice", "days before", "how long before", "deadline", "how early", "before renewal",
                "before the renewal"), ("notice", "before", "no later")),
    "renewal": (("renew", "auto-renew", "automatic"), ("renew",)),
    "cancel_method": (("how do i cancel", "how to cancel", "how can i cancel", "where do i cancel", "where can i cancel",
                       "steps to cancel", "cancel"), ("cancel",)),
}
ASPECT_QUERIES = {
    "penalty": "penalty or fee for early termination or cancellation",
    "refund": "refund of payments after cancelling",
    "notice": "notice period, how many days before renewal to cancel",
    "renewal": "automatic renewal of the subscription",
    "cancel_method": "how to cancel the subscription, where in the settings or account",
}
COST = ("how much", "cost", "price", "spend", "pay ", "paying", "total", "per month", "per year", "a month", "a year",
        "monthly", "yearly", "expensive")
OVERLAP = ("overlap", "duplicate", "similar", "same kind", "redundant", "do the same")
USAGE = ("last use", "last used", "when did i", "how long ago", "not used", "haven't used")
LIST = ("which subscriptions", "what subscriptions", "how many subscriptions", "list my", "list of my")
FUTURE = ("will the price", "will it cost", "will be", "next year", "going to cost", "in the future", "predict",
          "forecast")
NOT_NAMES = {"how", "what", "which", "when", "where", "why", "does", "do", "is", "are", "can", "i", "my", "pln",
             "eur", "usd", "gbp", "the", "a", "and", "or", "per", "if"}


@dataclass
class QuestionInfo:
    intent: str
    aspect: str | None = None
    services: list[str] = field(default_factory=list)
    unknown_names: list[str] = field(default_factory=list)
    wants_yearly: bool = False


def _variants(name: str) -> set[str]:
    folded = fold(name)
    plain = re.sub(r"[^a-z0-9 ]", "", folded).strip()
    return {folded, plain, plain.replace(" ", "")} - {""}


def mentioned(question: str, names: list[str]) -> list[str]:
    text = fold(question)
    flat = re.sub(r"[^a-z0-9 ]", "", text)
    return [n for n in names if any(v in text or v in flat for v in _variants(n))]


def unknown_names(question: str, known: list[str]) -> list[str]:
    """Capitalised, service-like tokens that are not known subscriptions (e.g. 'Disney+' when there is none)."""
    known_folded = set().union(*(_variants(n) for n in known)) if known else set()
    found = []
    for i, token in enumerate(re.findall(r"[A-Z][\w+.&-]*", question)):
        clean = re.sub(r"[^a-z0-9]", "", fold(token))
        sentence_start = question.strip().startswith(token) and i == 0
        if not clean or clean in NOT_NAMES or sentence_start:
            continue
        if not any(clean in k or k in clean for k in known_folded):
            found.append(token.rstrip(".,?"))
    return found


def detect_aspect(question: str) -> str | None:
    text = fold(question)
    for aspect, (triggers, _) in ASPECTS.items():
        if any(t in text for t in triggers):
            return aspect
    return None


def analyse(question: str, known: list[str]) -> QuestionInfo:
    text = f" {fold(question)} "
    services = mentioned(question, known)
    info = QuestionInfo(intent="unknown", services=services, unknown_names=unknown_names(question, known),
                        wants_yearly=any(w in text for w in ("per year", "a year", "yearly", "annual")))
    if any(w in text for w in FUTURE):
        info.intent = "future"
    elif any(w in text for w in OVERLAP):
        info.intent = "overlap"
    elif any(w in text for w in USAGE):
        info.intent = "usage"
    elif (aspect := detect_aspect(question)) is not None:
        info.intent, info.aspect = "terms", aspect
    elif any(w in text for w in COST):
        info.intent = "cost"
    elif any(w in text for w in LIST):
        info.intent = "list"
    return info


def supports(aspect: str | None, text: str) -> bool:
    """Whether a chunk or sentence contains evidence words for the aspect (the relevance gate)."""
    if aspect is None:
        return True
    folded = fold(text)
    return any(word in folded for word in ASPECTS[aspect][1])


def best_sentence(aspect: str | None, text: str) -> str | None:
    from core.textutil import sentences

    candidates = [s for s in sentences(re.sub(r"^\d+\.\s.*$", "", text, flags=re.M)) if supports(aspect, s)]
    if not candidates:
        return None
    if aspect:
        words = ASPECTS[aspect][1]
        candidates.sort(key=lambda s: -sum(fold(s).count(w) for w in words))
    return candidates[0].strip()
