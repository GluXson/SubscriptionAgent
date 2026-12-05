"""Bazowa klasa zadania LLM.

Kazde uzycie modelu to waskie zadanie o tym samym cyklu:

    prompt systemowy (llm/prompts/<prompt>.md) + dane wejsciowe jako JSON
    -> wywolanie modelu ze schematem JSON (Ollama `format`)
    -> parsowanie do modelu pydantic
    -> walidacja regul biznesowych (validate)
    -> przy bledzie: informacja zwrotna dla modelu i ponowienie
    -> gdy nadal zle albo model niedostepny: fallback (deterministyczny) lub None

Model nigdy nie podejmuje decyzji, ktorej Python nie moze sprawdzic.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, ClassVar, Generic, Literal, TypeVar

from pydantic import BaseModel, ValidationError

from core.paths import paths
from core.tracing import log_event
from llm.activity import ACTIVITY
from llm.client import LLMError, get_client

In = TypeVar("In")
Out = TypeVar("Out")


@dataclass
class TaskResult(Generic[Out]):
    value: Out | None
    source: Literal["llm", "fallback", "none"]
    attempts: int = 0
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.value is not None


def clean_text(raw: str) -> str:
    """Tekst z modelu: bez naglowkow markdown, nadmiarowych pustych linii i spacji."""
    text = re.sub(r"^#+\s*", "", raw.strip(), flags=re.M)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return re.sub(r"[ \t]{2,}", " ", text).strip()


@lru_cache(maxsize=None)
def load_prompt(name: str) -> str:
    return (paths.prompts / f"{name}.md").read_text(encoding="utf-8").strip()


class LLMTask(Generic[In, Out]):
    name: ClassVar[str]
    prompt: ClassVar[str]
    output_model: ClassVar[type[BaseModel] | None] = None
    max_attempts: ClassVar[int] = 2
    use_vision: ClassVar[bool] = False
    max_tokens: ClassVar[int] = 600
    max_chars: ClassVar[int] = 1500

    def render(self, inp: In) -> str:
        if isinstance(inp, BaseModel):
            return inp.model_dump_json(indent=2)
        return json.dumps(inp, ensure_ascii=False, indent=2, default=str)

    def images(self, inp: In) -> list[str] | None:
        return None

    def validate(self, inp: In, out: Out) -> list[str]:
        return []

    def fallback(self, inp: In) -> Out | None:
        return None

    def _parse(self, raw: str) -> Any:
        if self.output_model is None:
            return clean_text(raw)
        return self.output_model.model_validate_json(raw)

    def _guard(self, out: Any) -> list[str]:
        """Wspolne zabezpieczenia kazdej odpowiedzi tekstowej modelu."""
        if self.output_model is not None:
            return []
        problems = []
        if not out:
            problems.append("Odpowiedz jest pusta.")
        if len(out) > self.max_chars:
            problems.append(f"Odpowiedz jest za dluga (maksymalnie {self.max_chars} znakow).")
        if re.search(r"```|^\s*[{\[]|https?://", out, re.M):
            problems.append("Odpowiedz ma byc zwyklym tekstem: bez kodu, JSON i linkow.")
        return problems

    def _finish_without_llm(self, inp: In, attempts: int, errors: list[str]) -> TaskResult[Out]:
        value = self.fallback(inp)
        result = TaskResult(value, "fallback" if value is not None else "none", attempts, errors)
        log_event("llm_task", task=self.name, source=result.source, attempts=attempts, errors=errors)
        return result

    def run(self, inp: In) -> TaskResult[Out]:
        client = get_client()
        if client is None:
            return self._finish_without_llm(inp, 0, ["Model jezykowy jest niedostepny."])

        model = None
        if self.use_vision:
            model = client.vision_model
            if not model:
                return self._finish_without_llm(inp, 0, ["Brak modelu wizyjnego (llm.vision_model)."])

        schema = self.output_model.model_json_schema() if self.output_model else None
        messages: list[dict] = [
            {"role": "system", "content": load_prompt(self.prompt)},
            {"role": "user", "content": self.render(inp)},
        ]
        errors: list[str] = []
        attempt = 0

        for attempt in range(1, self.max_attempts + 1):
            raw = ""
            try:
                with ACTIVITY.track(self.name):
                    raw = client.chat(messages, schema=schema, images=self.images(inp), model=model,
                                      task=self.name, max_tokens=self.max_tokens)
                out = self._parse(raw)
                problems = self._guard(out) or self.validate(inp, out)
            except LLMError as error:
                errors.append(str(error))
                break
            except (ValidationError, ValueError) as error:
                problems = [f"Odpowiedz niezgodna ze schematem: {error}".splitlines()[0]]

            if not problems:
                log_event("llm_task", task=self.name, source="llm", attempts=attempt, errors=errors)
                return TaskResult(out, "llm", attempt, errors)

            errors.extend(problems)
            if attempt < self.max_attempts:
                messages += [
                    {"role": "assistant", "content": raw},
                    {"role": "user", "content": json.dumps(
                        {"bledy": problems, "instrukcja": "Popraw odpowiedz. Uzywaj wylacznie danych wejsciowych."},
                        ensure_ascii=False,
                    )},
                ]

        return self._finish_without_llm(inp, attempt, errors)
