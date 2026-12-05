"""Mala biblioteka logiki rozmytej (wnioskowanie Mamdaniego).

- zmienne lingwistyczne z trojkatnymi funkcjami przynaleznosci (z "ramionami" na krancach),
- reguly JEZELI ... I ... TO ..., gdzie I = minimum, a reguly lacza sie przez maksimum,
- wyostrzanie metoda srodka ciezkosci (centroid).

Uzywane do zamiany odpowiedzi na suwakach ("raczej tak", "przewaznie"...) na wagi i progi analizy.
"""

from __future__ import annotations

from dataclasses import dataclass

Triangle = tuple[float, float, float]

ANSWER_LEVELS: list[tuple[str, float]] = [
    ("niekoniecznie", -1.0),
    ("raczej nie", -0.5),
    ("obojętne", 0.0),
    ("raczej tak", 0.5),
    ("przeważnie", 1.0),
]


def triangle(x: float, a: float, b: float, c: float) -> float:
    """Trojkat (a, b, c); a == b lub b == c oznacza ramie (stale 1 poza wierzcholkiem)."""
    if x == b:
        return 1.0
    if x < b:
        if a == b:
            return 1.0
        return max(0.0, (x - a) / (b - a)) if x > a else 0.0
    if b == c:
        return 1.0
    return max(0.0, (c - x) / (c - b)) if x < c else 0.0


@dataclass
class Variable:
    name: str
    terms: dict[str, Triangle]
    low: float = 0.0
    high: float = 1.0

    def memberships(self, x: float) -> dict[str, float]:
        x = min(max(x, self.low), self.high)
        return {term: round(triangle(x, *shape), 4) for term, shape in self.terms.items()}

    def describe(self, x: float) -> str:
        """Np. 'raczej tak (60%), przewaznie (40%)'."""
        active = sorted(((m, t) for t, m in self.memberships(x).items() if m > 0.05), reverse=True)
        if len(active) == 1 or (active and active[0][0] > 0.95):
            return active[0][1]
        return ", ".join(f"{t} ({m:.0%})" for m, t in active[:2])


@dataclass
class Rule:
    when: list[tuple[str, str]]
    then: str


def infer(inputs: dict[str, float], variables: dict[str, Variable], rules: list[Rule],
          output: Variable, resolution: int = 201) -> float:
    strength: dict[str, float] = {}
    memberships = {name: variables[name].memberships(value) for name, value in inputs.items()}
    for rule in rules:
        if any(var not in memberships for var, _ in rule.when):
            continue
        level = min(memberships[var][term] for var, term in rule.when)
        strength[rule.then] = max(strength.get(rule.then, 0.0), level)

    numerator = denominator = 0.0
    step = (output.high - output.low) / (resolution - 1)
    for i in range(resolution):
        y = output.low + i * step
        mu = max((min(s, triangle(y, *output.terms[t])) for t, s in strength.items()), default=0.0)
        numerator += y * mu
        denominator += mu
    if denominator == 0:
        return (output.low + output.high) / 2
    return numerator / denominator


def answer_variable(name: str) -> Variable:
    terms = {}
    for i, (label, center) in enumerate(ANSWER_LEVELS):
        left = ANSWER_LEVELS[i - 1][1] if i > 0 else center
        right = ANSWER_LEVELS[i + 1][1] if i < len(ANSWER_LEVELS) - 1 else center
        terms[label] = (left, center, right)
    return Variable(name, terms, low=-1.0, high=1.0)


MULTIPLIER = Variable("mnoznik", {
    "mniej": (0.5, 0.6, 0.8),
    "trochę mniej": (0.65, 0.8, 0.95),
    "bez zmian": (0.85, 1.0, 1.15),
    "trochę więcej": (1.05, 1.2, 1.35),
    "więcej": (1.2, 1.4, 1.5),
}, low=0.5, high=1.5)

THRESHOLD = Variable("prog_wyniku", {
    "niski": (0.35, 0.38, 0.45),
    "lekko niski": (0.4, 0.45, 0.5),
    "średni": (0.45, 0.5, 0.55),
    "lekko wysoki": (0.5, 0.55, 0.6),
    "wysoki": (0.55, 0.62, 0.65),
}, low=0.35, high=0.65)

CUT = Variable("prog_rezygnacji", {
    "ostrożnie": (0.2, 0.25, 0.3),
    "dość ostrożnie": (0.25, 0.3, 0.35),
    "umiarkowanie": (0.3, 0.35, 0.4),
    "dość śmiało": (0.35, 0.42, 0.48),
    "śmiało": (0.42, 0.5, 0.55),
}, low=0.2, high=0.55)

ANSWER_TO_CUT = dict(zip([label for label, _ in ANSWER_LEVELS], CUT.terms))
ANSWER_TO_MULTIPLIER = dict(zip([label for label, _ in ANSWER_LEVELS], MULTIPLIER.terms))
ANSWER_TO_THRESHOLD = dict(zip([label for label, _ in ANSWER_LEVELS], reversed(list(THRESHOLD.terms))))
