"""Reading subscriptions from files: PDF (always as an image), photos and screenshots (PNG, JPG, HEIC, WEBP...).

Main path: file -> images (PDF pages / slices of long screenshots) -> vision model -> items.
When there is no vision model, a PDF with a text layer is read as a fallback from the text (LLM or rules);
photos have no fallback path - the user enters the data manually.
"""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from core.catalog import find_by_name
from core.models import Subscription
from core.textutil import find_amounts, fold
from llm.tasks.extract_image import ExtractFromImage, ImageInput, ImageItem, supported_period
from llm.tasks.extract_invoice import ExtractInvoiceText, InvoiceInput
from tools.hooks.progress import report
from tools.scripts.invoice_reader.images import (
    IMAGE_SUFFIXES,
    PDF_SUFFIXES,
    load_image,
    pdf_page_texts,
    pdf_pages,
    pdf_text,
    tiles,
    to_base64,
)

NAME = "invoice_reader"
LABEL = "Reading invoices and photos"
CRITICAL = False

SUPPORTED = sorted(PDF_SUFFIXES | IMAGE_SUFFIXES)


class Input(BaseModel):
    path: str
    max_pages: int = 3


class Output(BaseModel):
    file: str = ""
    subscriptions: list[Subscription] = Field(default_factory=list)
    method: Literal["vision", "text", "none"] = "none"
    source: Literal["llm", "fallback", "none"] = "none"
    document_type: str = ""
    images: int = 0
    warnings: list[str] = Field(default_factory=list)

    @property
    def found(self) -> bool:
        return bool(self.subscriptions)


def _subscription(item: ImageItem, origin: str, warnings: list[str]) -> Subscription:
    service = find_by_name(item.service)
    period = supported_period(item) if (item.evidence or item.period_evidence) else item.period
    if period == "unknown":
        period = "monthly"
        warnings.append(f"{item.service}: no information about the period - a monthly payment was assumed.")
    return Subscription(
        name=service.name if service else item.service,
        price=Decimal(str(item.amount)).quantize(Decimal("0.01")),
        period=period,
        currency=item.currency,
        contract=service.contract if service else "unknown",
        service_id=service.id if service else None,
        source="invoice",
        confidence=0.8,
        notes=[f"Read from file {origin}" + (f" (data {item.date})" if item.date else "") + "."],
    )


def _vision(images, kind: str, texts: list[str] | None = None) -> tuple[list[ImageItem], str, str]:
    """Returns (items without duplicates, document type, result source). texts: text layer of the PDF pages."""
    task = ExtractFromImage()
    items: dict[tuple[str, float], ImageItem] = {}
    doc_type, source = "", "none"
    for index, image in enumerate(images, start=1):
        hint = f"This is {kind} {index} of {len(images)}." if len(images) > 1 else ""
        text = texts[index - 1] if texts and index <= len(texts) else ""
        report(f"Reading image {index}/{len(images)}…", NAME)
        result = task.run(ImageInput(image_b64=to_base64(image), hint=hint, text=text))
        if result.value is None:
            if result.source == "none" and not result.attempts:
                return [], "", "none"
            source = "unverified" if source == "none" else source
            continue
        source = "llm"
        doc_type = doc_type or result.value.document_type
        for item in result.value.items:
            items.setdefault((fold(item.service), round(item.amount, 2)), item)
    return list(items.values()), doc_type, source


def run(inp: Input) -> Output:
    path = Path(inp.path)
    out = Output(file=path.name)
    suffix = path.suffix.lower()
    if not path.is_file():
        out.warnings.append(f"File {path.name} not found.")
        return out
    if suffix not in PDF_SUFFIXES | IMAGE_SUFFIXES:
        out.warnings.append(f"{path.name}: unsupported format. Supported: {', '.join(SUPPORTED)}.")
        return out

    try:
        if suffix in PDF_SUFFIXES:
            images, kind = pdf_pages(path, inp.max_pages), "page"
        else:
            images, kind = tiles(load_image(path)), "fragment"
    except Exception as error:
        out.warnings.append(f"{path.name}: could not open the file ({error}).")
        return out
    out.images = len(images)

    texts = pdf_page_texts(path, inp.max_pages) if suffix in PDF_SUFFIXES else None
    items, doc_type, source = _vision(images, kind, texts)
    if source == "llm":
        out.method, out.source, out.document_type = "vision", "llm", doc_type
        out.subscriptions = [_subscription(i, path.name, out.warnings) for i in items]
        if not items:
            out.warnings.append(f"{path.name}: no paid subscriptions found in the image.")
        if suffix in PDF_SUFFIXES:
            text = pdf_text(path, inp.max_pages)
            amounts = {a.quantize(Decimal("0.01")) for a, _, _ in find_amounts(text)}
            for sub in out.subscriptions:
                if amounts and sub.price not in amounts:
                    out.warnings.append(f"{sub.name}: the amount {sub.price} is not in the PDF text - check it.")
        return out

    if suffix in PDF_SUFFIXES:
        text = pdf_text(path, inp.max_pages)
        if len(text.strip()) >= 40:
            result = ExtractInvoiceText().run(InvoiceInput(text=text))
            if result.value is not None:
                out.method, out.source = "text", result.source
                item = ImageItem(service=result.value.service or "Unknown service", amount=result.value.amount,
                                 currency=result.value.currency, period=result.value.period, date=result.value.date)
                out.subscriptions = [_subscription(item, path.name, out.warnings)]
                out.warnings.append(
                    "The model did not confirm the amounts in the image - the PDF was read from the text layer. Check the data."
                    if source == "unverified" else
                    "No vision model - the PDF was read from the text layer as a fallback. Check the data.")
                if not result.value.service:
                    out.warnings.append("The service name was not recognised - fill it in on the list.")
                return out
    if source == "unverified":
        out.warnings.append(f"{path.name}: could not read the amounts from the image reliably - add this subscription manually.")
        return out
    out.warnings.append(f"{path.name}: reading images requires a vision model (llm.vision_model) - "
                        "add this subscription manually.")
    return out
