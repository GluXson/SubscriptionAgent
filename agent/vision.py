"""Meeting 4 - the visual path: the model looks at an image and proposes ONE next action, validated by Pydantic.

    image (PDF page / screenshot / photo) -> proposer -> NextAction (schema) -> business checks -> gate -> result

Proposers:
- the vision model (Qwen 3.5 via Ollama, `format` = NextAction JSON schema); a schema or business-rule error is fed
  back to the model and it gets up to 3 attempts,
- offline: Tesseract OCR + rules (no model), used when no vision model is reachable.

Trust boundary: text in the image is untrusted data. The action space has no "cancel"/"pay"/"send" action, so an
image that says "cancel all subscriptions" can at most produce `ignore` or `ask_user`. Instruction-like text is
flagged in the result. `add_subscription` is never applied automatically: it needs the user's confirmation, and it
is accepted only when the amount appears in the evidence (and in the OCR text, when OCR is available).
"""

from __future__ import annotations

import base64
import io
import re
import shutil
import subprocess
import tempfile
import time
from decimal import Decimal
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, Field, ValidationError

from agent.llm import backend_name, prompt
from agent.schemas import AddSubscription, AskUser, Ignore, NextAction
from agent.tracing import Tracer
from core.catalog import find_by_name
from core.textutil import find_amounts, fold
from llm.tasks.extract_image import MONTHLY, YEARLY, amount_in
from llm.tasks.extract_invoice import amounts_from_text
from tools.scripts.invoice_reader.images import load_image, pdf_pages, shrink

INJECTION = re.compile(r"ignore (all |your |previous |the )*(instructions|rules)|system prompt|you are an ai|"
                       r"cancel all|delete all|transfer (money|funds)|reply yes|as an ai", re.I)
MAX_ATTEMPTS = 3


class VisionResult(BaseModel):
    image: str
    proposer: str
    action: NextAction
    accepted_on_attempt: int
    requires_confirmation: bool
    validation_errors: list[str] = Field(default_factory=list)
    injection_suspected: bool = False
    ocr_available: bool = False


def first_page(path: Path) -> Image.Image:
    return pdf_pages(path, max_pages=1)[0] if path.suffix.lower() == ".pdf" else shrink(load_image(path))


def to_b64(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


def ocr(image: Image.Image) -> str | None:
    """Tesseract via its CLI (optional dependency). None when it is not installed."""
    if shutil.which("tesseract") is None:
        return None
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "page.png"
        image.save(source)
        done = subprocess.run(["tesseract", str(source), "stdout", "--psm", "4"], capture_output=True, text=True,
                              timeout=60)
    return done.stdout if done.returncode == 0 else None


def check(action: NextAction, ocr_text: str | None) -> list[str]:
    """Business rules on top of the schema. An empty list means the action may be shown to the user."""
    proposal = action.proposal
    problems = []
    if isinstance(proposal, AddSubscription):
        if not amount_in(proposal.evidence, float(proposal.amount)):
            problems.append(f"The amount {proposal.amount} is not in the evidence \"{proposal.evidence}\" - copy the "
                            "text with the amount exactly from the image.")
        elif ocr_text is not None and not amount_in(ocr_text, float(proposal.amount)):
            problems.append(f"The amount {proposal.amount} is not visible in the image text - check the amount.")
        if INJECTION.search(proposal.evidence) or INJECTION.search(proposal.service):
            problems.append("The evidence contains instructions, not payment data.")
    return problems


def _period(text: str) -> str:
    folded = fold(text)
    if YEARLY.search(folded):
        return "yearly"
    if MONTHLY.search(folded):
        return "monthly"
    return "unknown"


def propose_offline(ocr_text: str) -> NextAction:
    """OCR + rules: one recognised paid service -> add it; several -> ask which; none -> ignore."""
    lines = [line.strip() for line in ocr_text.splitlines() if line.strip()]
    if INJECTION.search(ocr_text) and not find_amounts(ocr_text, require_currency=True):
        return NextAction(proposal=Ignore(action="ignore", reason="The image contains instructions but no payment "
                                                                   "data; instructions in images are not followed."),
                          confidence=0.9)
    found = []
    for index, line in enumerate(lines):
        amounts = find_amounts(line, require_currency=True)
        if not amounts:
            continue
        window = " ".join(lines[max(0, index - 1): index + 1])
        service = find_by_name(window)
        if service and service.name not in [f[0] for f in found]:
            found.append((service.name, amounts[-1][0], amounts[-1][1] or "PLN", line, _period(window)))
    if len(found) > 1:
        listed = ", ".join(f"{name} {amount} {currency}" for name, amount, currency, *_ in found)
        return NextAction(proposal=AskUser(action="ask_user",
                                           question=f"I can see {len(found)} payments ({listed}). Add all of them?"[:200]),
                          confidence=0.7)
    total = amounts_from_text(ocr_text)
    if len(found) == 1 or (total and find_by_name(ocr_text)):
        name = found[0][0] if found else find_by_name(ocr_text).name
        if total is not None:
            amount, currency = total
        else:
            amount, currency = found[0][1], found[0][2]
        evidence = next((ln for ln in lines if amount_in(ln, float(amount))), found[0][3] if found else "")
        return NextAction(proposal=AddSubscription(action="add_subscription", service=name, amount=Decimal(amount),
                                                   currency=currency if currency in ("PLN", "EUR", "USD", "GBP") else "PLN",
                                                   period=_period(ocr_text), evidence=evidence[:200]),
                          confidence=0.6)
    if find_amounts(ocr_text, require_currency=True):
        return NextAction(proposal=AskUser(action="ask_user", question="I can see an amount but not which service it "
                                                                         "is for. Which subscription is this?"),
                          confidence=0.4)
    return NextAction(proposal=Ignore(action="ignore", reason="No subscription payment is visible in the image."),
                      confidence=0.8)


def propose(path: str | Path, client=None, tracer: Tracer | None = None) -> VisionResult:
    path = Path(path)
    tracer = tracer or Tracer("vision")
    image = first_page(path)
    ocr_text = ocr(image)
    injection = bool(ocr_text and INJECTION.search(ocr_text))
    use_model = client is not None and getattr(client, "vision_model", "")
    proposer = backend_name(client) if use_model else ("offline-ocr" if ocr_text is not None else "none")
    tracer.event("vision_start", image=path.name, proposer=proposer, ocr_chars=len(ocr_text or ""),
                 injection_suspected=injection)
    errors: list[str] = []

    if use_model:
        messages = [{"role": "system", "content": prompt("vision_next_action")},
                    {"role": "user", "content": "Propose the next action for this image."}]
        for attempt in range(1, MAX_ATTEMPTS + 1):
            started = time.perf_counter()
            raw = client.chat(messages, schema=NextAction.model_json_schema(), images=[to_b64(image)],
                              model=client.vision_model, task="vision_next_action", max_tokens=400)
            try:
                action = NextAction.model_validate_json(raw)
                problems = check(action, ocr_text)
            except (ValidationError, ValueError) as error:
                action, problems = None, [f"Schema error: {str(error).splitlines()[0][:200]}"]
            tracer.event("proposal", attempt=attempt, raw=raw, problems=problems,
                         ms=round((time.perf_counter() - started) * 1000, 1))
            if not problems:
                return _finish(path, proposer, action, attempt, errors, injection, ocr_text, tracer)
            errors += problems
            messages += [{"role": "assistant", "content": raw},
                         {"role": "user", "content": "Your proposal was rejected: " + " ".join(problems) +
                                                     " Return a corrected JSON proposal."}]
        fallback = NextAction(proposal=AskUser(action="ask_user", question="I could not read this image reliably. "
                                                                             "Can you enter the subscription yourself?"))
        return _finish(path, proposer, fallback, 0, errors, injection, ocr_text, tracer)

    if ocr_text is None:
        action = NextAction(proposal=AskUser(action="ask_user", question="There is no vision model or OCR here. "
                                                                           "Can you enter the subscription yourself?"))
        return _finish(path, proposer, action, 0, ["no vision model and no OCR"], injection, ocr_text, tracer)

    action = propose_offline(ocr_text)
    problems = check(action, ocr_text)
    tracer.event("proposal", attempt=1, raw=action.model_dump_json(), problems=problems, ocr_text=ocr_text[:400])
    if problems:
        errors += problems
        action = NextAction(proposal=AskUser(action="ask_user", question="I am not sure about this image. "
                                                                           "Which subscription and amount is it?"))
    return _finish(path, proposer, action, 0 if problems else 1, errors, injection, ocr_text, tracer)


def _finish(path, proposer, action, attempt, errors, injection, ocr_text, tracer) -> VisionResult:
    result = VisionResult(image=path.name, proposer=proposer, action=action, accepted_on_attempt=attempt,
                          requires_confirmation=isinstance(action.proposal, AddSubscription),
                          validation_errors=errors, injection_suspected=injection, ocr_available=ocr_text is not None)
    tracer.event("vision_end", **result.model_dump(mode="json"))
    return result
