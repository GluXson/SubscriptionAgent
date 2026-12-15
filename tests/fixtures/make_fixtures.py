"""Regenerates the invoice fixtures in tests/fixtures/invoices (needs fpdf2 and Pillow).

    python tests/fixtures/make_fixtures.py
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).parent / "invoices"


def invoice_with_text() -> None:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in ("Netflix International B.V.", "Subscription payment confirmation", "Issue date: 2026-11-05",
                 "Plan: Standard (billed monthly)", "Net: 39.84 PLN   VAT 23%: 9.16 PLN", "Amount due: 49.00 PLN"):
        pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(HERE / "invoice_netflix.pdf"))


def scan_without_text() -> None:
    image = Image.new("RGB", (1240, 1754), "white")
    ImageDraw.Draw(image).text((180, 320), "Invoice - Amount due 59.99 PLN", fill="black")
    image.save(HERE / "scan_without_text.pdf", "PDF", resolution=150)


if __name__ == "__main__":
    invoice_with_text()
    scan_without_text()
    print("Saved:", *sorted(p.name for p in HERE.glob("*.pdf")))
