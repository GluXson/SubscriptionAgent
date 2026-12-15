"""invoice_reader tests: PDF as an image, consistency with the text, long screenshots, HEIC/WEBP, no model."""

from decimal import Decimal

from _helpers import FIXTURES
from PIL import Image, ImageDraw

from core.registry import tools

INVOICE = str(FIXTURES / "invoices" / "invoice_netflix.pdf")
SCAN = str(FIXTURES / "invoices" / "scan_without_text.pdf")
NETFLIX = {"document_type": "invoice",
           "items": [{"service": "Netflix", "amount": 49.0, "currency": "PLN", "period": "monthly", "date": "2026-11-05",
                      "evidence": "Amount due: 49.00 PLN", "period_evidence": "monthly subscription"}]}


def phone_screenshot(path, size=(1080, 2400)):
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(["Subscriptions", "Spotify Premium 26.99 PLN/month", "YouTube Premium 29.99 PLN/month"]):
        draw.text((60, 200 + i * 120), line, fill="black")
    image.save(path)
    return str(path)


def test_pdf_is_read_as_image(fake_llm):
    fake_llm.vision_model = "fake-vision"
    fake_llm.respond("extract_image", NETFLIX)
    out = tools.call("invoice_reader", path=INVOICE)
    assert out.method == "vision" and out.source == "llm" and out.images == 1
    assert fake_llm.images, "the PDF page must reach the model as an image"
    sub = out.subscriptions[0]
    assert sub.name == "Netflix" and sub.price == Decimal("49.00") and sub.source == "invoice"
    assert not any("PDF text" in w for w in out.warnings)


def test_vision_amount_checked_against_pdf_text(fake_llm):
    fake_llm.vision_model = "fake-vision"
    wrong = {"document_type": "invoice",
             "items": [{"service": "Netflix", "amount": 94.0, "currency": "PLN", "period": "monthly", "date": "",
                        "evidence": "Amount due: 94.00 PLN", "period_evidence": ""}]}
    fake_llm.respond("extract_image", wrong)
    out = tools.call("invoice_reader", path=INVOICE)
    assert fake_llm.calls_for("extract_image") == 3
    assert out.method == "text" and out.subscriptions[0].price == Decimal("49.00")
    assert any("did not confirm" in w for w in out.warnings)
    feedback = fake_llm.calls[1][1][-1]["content"]
    assert "94.0" in feedback and "document text" in feedback


def test_amount_without_evidence_is_rejected_then_corrected(fake_llm, sandbox):
    fake_llm.vision_model = "fake-vision"
    invented = {"document_type": "receipt",
                "items": [{"service": "Tidal", "amount": 29.99, "currency": "PLN", "period": "yearly", "date": "",
                           "evidence": "Tidal HiFi", "period_evidence": ""}]}
    fixed = {"document_type": "receipt",
             "items": [{"service": "Tidal", "amount": 29.99, "currency": "PLN", "period": "yearly", "date": "",
                        "evidence": "TIDAL 29,99 PLN", "period_evidence": ""}]}
    fake_llm.respond("extract_image", invented, fixed)
    image = Image.new("RGB", (800, 1000), "white")
    image.save(sandbox / "paragon.jpg")
    out = tools.call("invoice_reader", path=str(sandbox / "paragon.jpg"))
    assert fake_llm.calls_for("extract_image") == 2
    tidal = out.subscriptions[0]
    assert tidal.price == Decimal("29.99") and tidal.period == "monthly"
    assert any("no information about the period" in w for w in out.warnings)


def test_yearly_period_needs_evidence(fake_llm, sandbox):
    fake_llm.vision_model = "fake-vision"
    yearly = {"document_type": "invoice",
              "items": [{"service": "Spotify Premium", "amount": 239.88, "currency": "PLN", "period": "yearly",
                         "date": "", "evidence": "Amount due: 239.88 PLN", "period_evidence": "Yearly plan"}]}
    fake_llm.respond("extract_image", yearly)
    image = Image.new("RGB", (800, 1000), "white")
    image.save(sandbox / "invoice.png")
    spotify = tools.call("invoice_reader", path=str(sandbox / "invoice.png")).subscriptions[0]
    assert spotify.period == "yearly" and spotify.monthly_price == Decimal("19.99")


def test_tall_phone_screenshot_is_tiled_and_merged(fake_llm, sandbox):
    fake_llm.vision_model = "fake-vision"
    items = [{"service": "Spotify Premium", "amount": 26.99, "currency": "PLN", "period": "monthly", "date": "",
              "evidence": "Spotify Premium 26.99 PLN/month", "period_evidence": "/month"},
             {"service": "YouTube Premium", "amount": 29.99, "currency": "PLN", "period": "monthly", "date": "",
              "evidence": "YouTube Premium 29.99 PLN/month", "period_evidence": "/month"}]
    fake_llm.respond("extract_image", {"document_type": "screenshot", "items": items})
    out = tools.call("invoice_reader", path=phone_screenshot(sandbox / "screen.png"))
    assert out.images >= 2
    assert len(fake_llm.images) == out.images
    assert sorted(s.name for s in out.subscriptions) == ["Spotify", "YouTube Premium"]


def test_heic_and_webp_from_phone(fake_llm, sandbox):
    fake_llm.vision_model = "fake-vision"
    fake_llm.respond("extract_image", NETFLIX)
    image = Image.new("RGB", (1170, 1500), "white")
    for name in ("foto.heic", "messenger.webp", "photo.jpg"):
        image.save(sandbox / name)
        out = tools.call("invoice_reader", path=str(sandbox / name))
        assert out.method == "vision" and out.subscriptions, name


def test_without_vision_model_pdf_falls_back_to_text():
    out = tools.call("invoice_reader", path=INVOICE)
    assert out.method == "text" and out.source == "fallback"
    assert out.subscriptions[0].price == Decimal("49.00")
    assert any("fallback" in w for w in out.warnings)


def test_without_vision_model_scan_asks_for_manual_entry():
    out = tools.call("invoice_reader", path=SCAN)
    assert not out.subscriptions and out.method == "none"
    assert any("vision model" in w for w in out.warnings)


def test_unsupported_and_missing_files(sandbox):
    (sandbox / "note.txt").write_text("x")
    assert tools.call("invoice_reader", path=str(sandbox / "note.txt")).warnings
    assert tools.call("invoice_reader", path="missing.pdf").warnings
