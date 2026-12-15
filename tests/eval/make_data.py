"""Generator of model-evaluation data (tests/eval/data): PDF invoices, scans, phone screenshots.

Run once by the author of the set (needs fpdf2 and the DejaVu font); the generated files are
in the repository, so they are not needed for the evaluation itself (run.py). Expected results are in cases.py.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

DATA = Path(__file__).parent / "data"
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
REGULAR, BOLD = FONT_DIR / "DejaVuSans.ttf", FONT_DIR / "DejaVuSans-Bold.ttf"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(BOLD if bold else REGULAR), size)


def invoice_pdf(name: str, seller: str, lines: list[tuple[str, str]], footer: list[str], pages: int = 1) -> None:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.add_font("dv", "", str(REGULAR))
    pdf.add_font("dv", "B", str(BOLD))
    for page in range(pages):
        pdf.add_page()
        pdf.set_font("dv", "B", 16)
        pdf.cell(0, 10, seller, new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("dv", "", 10)
        if page == 0:
            pdf.cell(0, 6, "1 Example Street, 00-001 Warsaw, VAT ID PL5250000000", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(4)
            pdf.set_font("dv", "B", 13)
            pdf.cell(0, 8, f"VAT invoice no. FV/{random.randint(100, 999)}/11/2026", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("dv", "", 10)
            pdf.cell(0, 6, "Issue date: 2026-11-05   Buyer: John Smith", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(6)
            for left, right in lines:
                pdf.cell(130, 7, left, border=1)
                pdf.cell(50, 7, right, border=1, align="R", new_x="LMARGIN", new_y="NEXT")
            if pages > 1:
                pdf.ln(6)
                pdf.cell(0, 6, "Continued on the next page.", new_x="LMARGIN", new_y="NEXT")
        if page == pages - 1:
            pdf.ln(8)
            for index, text in enumerate(footer):
                pdf.set_font("dv", "B" if index == len(footer) - 1 else "", 12)
                pdf.cell(0, 8, text, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(DATA / name))


def canvas(size: tuple[int, int], color: str = "white") -> tuple[Image.Image, ImageDraw.ImageDraw]:
    image = Image.new("RGB", size, color)
    return image, ImageDraw.Draw(image)


def phone(name: str, title: str, rows: list[tuple[str, str]], height: int = 2340, gap: int = 150,
          dark: bool = False) -> None:
    bg, fg, sub = ("#111318", "#f1f3f5", "#9aa0a6") if dark else ("#ffffff", "#111111", "#666666")
    image, draw = canvas((1080, height), bg)
    draw.text((60, 70), "21:37", font=font(40), fill=fg)
    draw.text((60, 190), title, font=font(64, True), fill=fg)
    y = 360
    for main, detail in rows:
        draw.rounded_rectangle((40, y - 20, 1040, y + gap - 40), 24, outline=sub, width=2)
        draw.text((80, y), main, font=font(46, True), fill=fg)
        draw.text((80, y + 60), detail, font=font(38), fill=sub)
        y += gap
    image.save(DATA / name)


def photo_of(image: Image.Image, name: str, angle: float = 3.5) -> None:
    """Photo of a sheet: rotation, grey background, slight blur and noise."""
    rotated = image.rotate(angle, expand=True, fillcolor="#7a7f85")
    background, _ = canvas((rotated.width + 160, rotated.height + 160), "#7a7f85")
    background.paste(rotated, (80, 80))
    noisy = background.filter(ImageFilter.GaussianBlur(0.8))
    pixels = noisy.load()
    rng = random.Random(7)
    for _ in range(noisy.width * noisy.height // 40):
        x, y = rng.randrange(noisy.width), rng.randrange(noisy.height)
        r, g, b = pixels[x, y]
        d = rng.randint(-25, 25)
        pixels[x, y] = (max(0, min(255, r + d)), max(0, min(255, g + d)), max(0, min(255, b + d)))
    noisy.convert("RGB").save(DATA / name, quality=82)


def main() -> None:
    random.seed(1)
    DATA.mkdir(parents=True, exist_ok=True)

    invoice_pdf("invoice_spotify_yearly.pdf", "Spotify AB",
                [("Spotify Premium Individual - yearly plan (12 months)", "195.02 PLN"), ("VAT 23%", "44.86 PLN")],
                ["Period: 2026-11-05 - 2027-11-04", "Total net: 195.02 PLN", "Amount due: 239.88 PLN"])
    invoice_pdf("invoice_netflix_net_vat.pdf", "Netflix International B.V.",
                [("Netflix Standard - monthly subscription", "39.84 PLN"), ("VAT 23%", "9.16 PLN")],
                ["Billing period: 2026-11-01 - 2026-11-30", "Net amount: 39.84 PLN", "Gross amount: 49.00 PLN"])
    invoice_pdf("invoice_openai_usd.pdf", "OpenAI, LLC",
                [("ChatGPT Plus Subscription (monthly)", "$20.00"), ("Tax", "$0.00")],
                ["Billing period: Nov 5 – Dec 4, 2026", "Amount due: $20.00 USD"])
    invoice_pdf("invoice_dazn_eur.pdf", "DAZN Limited",
                [("DAZN - monthly access", "24.38 €"), ("VAT 23%", "5.61 €")],
                ["Total due: 29.99 €"])
    invoice_pdf("invoice_two_pages_m365.pdf", "Microsoft Ireland Operations Ltd",
                [("Microsoft 365 Business Standard - yearly subscription", "1,003.66 PLN"),
                 ("Number of licences: 1", ""), ("VAT 23%", "230.84 PLN")],
                ["Total gross: 1,234.50 PLN", "Amount due: 1,234.50 PLN"], pages=2)

    image, draw = canvas((1240, 1754))
    draw.text((90, 90), "CANAL+ Polska S.A.", font=font(48, True), fill="black")
    draw.text((90, 190), "Payment confirmation", font=font(36), fill="black")
    for i, line in enumerate(["Package: CANAL+ Series and Films", "Monthly fee", "Date: 2026-11-10",
                              "Amount due: 59.00 PLN"]):
        draw.text((90, 320 + i * 80), line, font=font(34, i == 3), fill="black")
    photo_of(image, "scan_canal_plus.jpg")

    phone("appstore_subscriptions.png", "Subscriptions", [
        ("Apple Music", "21.99 PLN/month · Renews Dec 12"),
        ("iCloud+ 50 GB", "4.99 PLN/month · Renews Dec 3"),
        ("Tinder Gold", "59.99 PLN/month · Renews Dec 20"),
        ("Duolingo Super", "239.99 PLN/year · Renews Mar 1"),
    ])
    phone("bank_notifications.png", "Notifications", [
        ("Card payment", "NETFLIX.COM  49.00 PLN"),
        ("Card payment", "Spotify P2D5E8  26.99 PLN"),
        ("Card payment", "ZABKA Z4512 WARSAW  12.50 PLN"),
        ("Incoming transfer", "From: Anna Nowak  150.00 PLN"),
    ], dark=True)
    phone("google_play.png", "Payments & subscriptions", [
        ("Disney+", "37.99 PLN monthly · next payment Dec 12"),
        ("Max", "29.99 PLN monthly · next payment Dec 18"),
    ])
    rows = [(n, d) for n, d in [
        ("YouTube Premium", "29.99 PLN/month"), ("Storytel", "39.90 PLN/month"), ("Xbox Game Pass Ultimate", "54.99 PLN/month"),
        ("NordVPN", "249.00 PLN/year"), ("Canva Pro", "53.99 PLN/month"), ("Legimi", "34.99 PLN/month")]]
    phone("long_screenshot.png", "My subscriptions", [r for pair in zip(rows, [("—", " ")] * 6, strict=True) for r in pair][:-1],
          height=5200, gap=380)

    image, draw = canvas((1080, 1400), "#f4efe6")
    for i in range(12):
        draw.ellipse((100 + i * 70, 200 + (i % 3) * 120, 260 + i * 70, 360 + (i % 3) * 120), outline="#c9a46b", width=6)
    draw.text((120, 1100), "Holidays 2026 :)", font=font(60, True), fill="#4a3b2a")
    image.save(DATA / "no_subscriptions.png")

    image, draw = canvas((1080, 1800))
    draw.text((60, 80), "Xbox", font=font(56, True), fill="#107c10")
    for i, line in enumerate(["Purchase confirmation", "Xbox Game Pass Ultimate", "Price: 54.99 PLN",
                              "The subscription renews every month.", "Order no. 4417-2210"]):
        draw.text((60, 260 + i * 90), line, font=font(42, i in (1, 2)), fill="#222222")
    image.save(DATA / "email_xbox.png")
    print("Data written to", DATA)


if __name__ == "__main__":
    sys.exit(main())
