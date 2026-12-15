"""Generates demo/statement_scan.pdf: a fictional 3-page bank statement (September - November 2026), saved as a
scan (images only, no text layer). The subscription payments match demo/data.py:statement_subscriptions().

    python demo/make_statement.py      (needs Pillow and the DejaVu fonts)
"""

from __future__ import annotations

import random
from decimal import Decimal
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).with_name("statement_scan.pdf")
FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")
W, H = 1240, 1754

SUBSCRIPTIONS = [  # (day, description, amount)
    (3, "NETFLIX.COM  866-579-7172  NLD", "-67.00"),
    (7, "Spotify P2A9F4C1D7  STOCKHOLM  SWE", "-37.99"),
    (9, "DISNEY PLUS  LONDON  GBR", "-37.99"),
    (14, "TIDAL.COM  NEW YORK  USA", "-29.99"),
    (18, "APPLE.COM/BILL  ITUNES.COM  IRL", "-21.99"),
    (22, "GOOGLE *YouTubePremium  g.co/helppay#  IRL", "-29.99"),
]
OTHER = [  # (day, type, description, amount)
    (1, "Incoming transfer", "SALARY 09/2026  NOVITECH LTD", "8450.00"),
    (2, "Outgoing transfer", "RENT  FLAT 14/7", "-2600.00"),
    (4, "Card payment", "GROCERY MARKET 4521  WARSAW", "-54.05"),
    (5, "BLIK", "FOOD DELIVERY ONLINE", "-73.30"),
    (10, "Standing order", "PGE ELECTRICITY  ACCOUNT 0048211", "-186.40"),
    (15, "Standing order", "ORANGE MOBILE PLAN", "-59.99"),
    (16, "Card payment", "PETROL STATION 4417  WARSAW", "-246.22"),
    (20, "Incoming transfer", "FROM: ANNA K.  CINEMA TICKETS", "120.00"),
    (24, "Card payment", "GROCERY MARKET 4521  WARSAW", "-81.25"),
    (27, "Card payment", "PHARMACY 112  WARSAW", "-78.43"),
]
MONTHS = [("September", 9, 30), ("October", 10, 31), ("November", 11, 30)]


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")), size)


def month_rows(month: int) -> list[tuple[int, str, str, str, bool]]:
    rows = [(d, "Card payment", text, amount, True) for d, text, amount in SUBSCRIPTIONS]
    rows += [(d, kind, text, amount, False) for d, kind, text, amount in OTHER]
    hbo = "-39.99" if month < 11 else "-44.99"
    rows.append((12, "Card payment", "HBO MAX  HBOMAX.COM  NLD", hbo if month > 9 else "-44.99", True))
    if month == 9:
        rows.append((13, "Refund", "HBO MAX  HBOMAX.COM  NLD  CORRECTION", "44.99", True))
    if month >= 10:
        rows.append((25, "Card payment", "Spotify P3K7B2E8A0  STOCKHOLM  SWE", "-23.99", True))
    if month == 11:
        rows.append((22, "Card payment", "GOOGLE *YouTubePremium  g.co/helppay#  IRL", "-29.99", True))
    return sorted(rows, key=lambda r: r[0])


def page(index: int, name: str, month: int, last_day: int, opening: Decimal) -> tuple[Image.Image, Decimal]:
    image = Image.new("RGB", (W, H), "white")
    draw = ImageDraw.Draw(image)
    draw.text((70, 60), "NORDWAVE BANK", font=font(46, True), fill="#111111")
    draw.text((70, 120), "Nordwave Bank Ltd. (fictional bank) - 1 Example Street, 00-001 Warsaw", font=font(16), fill="#444")
    draw.text((820, 60), "ACCOUNT STATEMENT", font=font(26, True), fill="#111111")
    draw.text((820, 100), f"no. 2026/{month:02d}/001 - page {index}", font=font(16), fill="#444")
    draw.text((70, 180), "Account holder:", font=font(18, True), fill="#111")
    draw.text((70, 206), "JOHN TESTER\n7/3 Example Street, 50-000 Wroclaw\nOpening balance: " + f"{opening:,.2f} PLN",
              font=font(17), fill="#111", spacing=6)
    draw.text((640, 180), "Period:", font=font(18, True), fill="#111")
    draw.text((640, 206), f"2026-{month:02d}-01 - 2026-{month:02d}-{last_day} ({name.upper()} 2026)\n"
                          "Account: Personal Account, PLN\nIBAN: PL00 0000 0000 0000 0000 0000 0000",
              font=font(17), fill="#111", spacing=6)
    y = 320
    draw.rectangle((60, y - 8, W - 60, y + 28), fill="#e6e8eb")
    for x, label in ((70, "Date"), (210, "Type"), (420, "Description"), (930, "Amount"), (1060, "Balance")):
        draw.text((x, y), label, font=font(17, True), fill="#111")
    y += 44
    balance, credits, debits = opening, Decimal(0), Decimal(0)
    for day, kind, text, amount, bold in month_rows(month):
        value = Decimal(amount)
        balance += value
        credits += value if value > 0 else 0
        debits += value if value < 0 else 0
        f = font(16, bold)
        draw.text((70, y), f"2026-{month:02d}-{day:02d}", font=f, fill="#111")
        draw.text((210, y), kind, font=f, fill="#111")
        draw.text((420, y), text[:44], font=f, fill="#111")
        draw.text((930, y), f"{value:,.2f}", font=f, fill="#111")
        draw.text((1060, y), f"{balance:,.2f}", font=font(16), fill="#111")
        draw.line((60, y + 30, W - 60, y + 30), fill="#e3e3e3")
        y += 40
    y += 30
    for label, value in (("Total credits:", credits), ("Total debits:", debits), ("Closing balance:", balance)):
        draw.text((760, y), label, font=font(19, True), fill="#111")
        draw.text((1000, y), f"{value:,.2f} PLN", font=font(19, True), fill="#111")
        y += 34
    draw.text((70, H - 80), "Document generated electronically. Fictional bank, fictional data - for the demo only.",
              font=font(14), fill="#666")
    return scanned(image, seed=index), balance


def scanned(image: Image.Image, seed: int) -> Image.Image:
    rng = random.Random(seed)
    rotated = image.rotate(rng.uniform(-0.6, 0.6), expand=False, fillcolor="white", resample=Image.BICUBIC)
    blurred = rotated.filter(ImageFilter.GaussianBlur(0.6)).convert("L")
    pixels = blurred.load()
    for _ in range(W * H // 60):
        x, y = rng.randrange(W), rng.randrange(H)
        pixels[x, y] = max(0, min(255, pixels[x, y] + rng.randint(-40, 40)))
    return blurred.convert("RGB")


def main() -> None:
    pages, balance = [], Decimal("3124.58")
    for index, (name, month, last_day) in enumerate(MONTHS, start=1):
        image, balance = page(index, name, month, last_day, balance)
        pages.append(image)
    pages[0].save(OUT, "PDF", save_all=True, append_images=pages[1:], resolution=150)
    print("Saved", OUT)


if __name__ == "__main__":
    main()
