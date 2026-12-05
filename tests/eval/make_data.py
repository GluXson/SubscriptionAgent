"""Generator danych do oceny modeli (tests/eval/data): faktury PDF, skany, zrzuty z telefonu.

Uruchamiany raz przez autora zestawu (potrzebuje fpdf2 i czcionki DejaVu); wygenerowane pliki sa
w repozytorium, wiec do samej oceny (run.py) nie sa potrzebne. Oczekiwane wyniki sa w cases.py.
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
            pdf.cell(0, 6, "ul. Przykładowa 1, 00-001 Warszawa, NIP 525-000-00-00", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(4)
            pdf.set_font("dv", "B", 13)
            pdf.cell(0, 8, f"Faktura VAT nr FV/{random.randint(100, 999)}/11/2026", new_x="LMARGIN", new_y="NEXT")
            pdf.set_font("dv", "", 10)
            pdf.cell(0, 6, "Data wystawienia: 2026-11-05   Nabywca: Jan Kowalski", new_x="LMARGIN", new_y="NEXT")
            pdf.ln(6)
            for left, right in lines:
                pdf.cell(130, 7, left, border=1)
                pdf.cell(50, 7, right, border=1, align="R", new_x="LMARGIN", new_y="NEXT")
            if pages > 1:
                pdf.ln(6)
                pdf.cell(0, 6, "Ciąg dalszy na następnej stronie.", new_x="LMARGIN", new_y="NEXT")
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
    """Zdjecie kartki: obrot, szare tlo, lekkie rozmycie i szum."""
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

    invoice_pdf("faktura_spotify_roczna.pdf", "Spotify AB",
                [("Spotify Premium Individual – plan roczny (12 miesięcy)", "195,02 zł"), ("VAT 23%", "44,86 zł")],
                ["Okres: 2026-11-05 – 2027-11-04", "Razem netto: 195,02 zł", "Do zapłaty: 239,88 zł"])
    invoice_pdf("faktura_netflix_netto_vat.pdf", "Netflix International B.V.",
                [("Netflix Standard – abonament miesięczny", "39,84 zł"), ("VAT 23%", "9,16 zł")],
                ["Okres rozliczeniowy: 01.11.2026 – 30.11.2026", "Kwota netto: 39,84 zł", "Kwota brutto: 49,00 zł"])
    invoice_pdf("faktura_openai_usd.pdf", "OpenAI, LLC",
                [("ChatGPT Plus Subscription (monthly)", "$20.00"), ("Tax", "$0.00")],
                ["Billing period: Nov 5 – Dec 4, 2026", "Amount due: $20.00 USD"])
    invoice_pdf("faktura_dazn_eur.pdf", "DAZN Limited",
                [("DAZN – miesięczny dostęp", "24,38 €"), ("VAT 23%", "5,61 €")],
                ["Suma do zapłaty: 29,99 €"])
    invoice_pdf("faktura_dwie_strony_m365.pdf", "Microsoft Ireland Operations Ltd",
                [("Microsoft 365 Business Standard – subskrypcja roczna", "1 003,66 zł"),
                 ("Liczba licencji: 1", ""), ("VAT 23%", "230,84 zł")],
                ["Razem brutto: 1 234,50 zł", "Do zapłaty: 1 234,50 zł"], pages=2)

    image, draw = canvas((1240, 1754))
    draw.text((90, 90), "CANAL+ Polska S.A.", font=font(48, True), fill="black")
    draw.text((90, 190), "Potwierdzenie płatności", font=font(36), fill="black")
    for i, line in enumerate(["Pakiet: CANAL+ Seriale i Filmy", "Opłata miesięczna", "Data: 2026-11-10",
                              "Do zapłaty: 59,00 zł"]):
        draw.text((90, 320 + i * 80), line, font=font(34, i == 3), fill="black")
    photo_of(image, "skan_canal_plus.jpg")

    phone("appstore_subskrypcje.png", "Subskrypcje", [
        ("Apple Music", "21,99 zł/mies. · Odnawia się 12 gru"),
        ("iCloud+ 50 GB", "4,99 zł/mies. · Odnawia się 3 gru"),
        ("Tinder Gold", "59,99 zł/mies. · Odnawia się 20 gru"),
        ("Duolingo Super", "239,99 zł/rok · Odnawia się 1 mar"),
    ])
    phone("bank_powiadomienia.png", "Powiadomienia", [
        ("Płatność kartą", "NETFLIX.COM  49,00 PLN"),
        ("Płatność kartą", "Spotify P2D5E8  26,99 PLN"),
        ("Płatność kartą", "ZABKA Z4512 WARSZAWA  12,50 PLN"),
        ("Przelew przychodzący", "Od: Anna Nowak  150,00 PLN"),
    ], dark=True)
    phone("google_play.png", "Płatności i subskrypcje", [
        ("Disney+", "37,99 zł miesięcznie · następna płatność 12 gru"),
        ("Max", "29,99 zł miesięcznie · następna płatność 18 gru"),
    ])
    rows = [(n, d) for n, d in [
        ("YouTube Premium", "29,99 zł/mies."), ("Storytel", "39,90 zł/mies."), ("Xbox Game Pass Ultimate", "54,99 zł/mies."),
        ("NordVPN", "249,00 zł/rok"), ("Canva Pro", "53,99 zł/mies."), ("Legimi", "34,99 zł/mies.")]]
    phone("dlugi_zrzut.png", "Moje subskrypcje", [r for pair in zip(rows, [("—", " ")] * 6, strict=True) for r in pair][:-1],
          height=5200, gap=380)

    image, draw = canvas((1080, 1400), "#f4efe6")
    for i in range(12):
        draw.ellipse((100 + i * 70, 200 + (i % 3) * 120, 260 + i * 70, 360 + (i % 3) * 120), outline="#c9a46b", width=6)
    draw.text((120, 1100), "Wakacje 2026 :)", font=font(60, True), fill="#4a3b2a")
    image.save(DATA / "bez_subskrypcji.png")

    image, draw = canvas((1080, 1800))
    draw.text((60, 80), "Xbox", font=font(56, True), fill="#107c10")
    for i, line in enumerate(["Potwierdzenie zakupu", "Xbox Game Pass Ultimate", "Cena: 54,99 zł",
                              "Subskrypcja odnawia się co miesiąc.", "Zamówienie nr 4417-2210"]):
        draw.text((60, 260 + i * 90), line, font=font(42, i in (1, 2)), fill="#222222")
    image.save(DATA / "email_xbox.png")
    print("Zapisano dane w", DATA)


if __name__ == "__main__":
    sys.exit(main())
