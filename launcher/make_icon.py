"""Generuje ikone aplikacji: strzalka "odnawiania" (subskrypcja) wokol monety, gradient zielony -> zolty
na ciemnym tle. Proste, grube ksztalty - czytelne takze w 16 px na pasku zadan.

    python launcher/make_icon.py   ->  launcher/icon.ico (exe), ui/static/favicon.ico (okno, pasek zadan),
                                       ui/static/icon.png i favicon.png (strona)
Rysowane w 4x wiekszej skali i zmniejszane - gladkie krawedzie bez artefaktow.
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
SIZE = 1024
SCALE = 4
GREEN, LIME, YELLOW = (34, 197, 94), (132, 204, 22), (250, 204, 21)
DARK, DARKER = (32, 36, 40), (20, 23, 26)


def diagonal_gradient(size: int, colors: list[tuple[int, int, int]]) -> Image.Image:
    small = 256
    image = Image.new("RGB", (small, small))
    pixels = image.load()
    for y in range(small):
        for x in range(small):
            t = (x + (small - 1 - y)) / (2 * (small - 1))
            position = t * (len(colors) - 1)
            i = min(int(position), len(colors) - 2)
            local = position - i
            a, b = colors[i], colors[i + 1]
            pixels[x, y] = tuple(round(a[k] + (b[k] - a[k]) * local) for k in range(3))
    return image.resize((size, size), Image.BICUBIC)


def ring_mask(size: int, simple: bool = False) -> Image.Image:
    """Lukowa strzalka ok. 290 stopni z grotem - symbol odnawiajacej sie subskrypcji."""
    mask = Image.new("L", (size, size), 0)
    d = ImageDraw.Draw(mask)
    center, radius, width = size / 2, size * (0.34 if simple else 0.33), size * (0.12 if simple else 0.085)
    start, end = -60, 215
    box = (center - radius, center - radius, center + radius, center + radius)
    d.arc(box, start=start, end=end, fill=255, width=round(width))
    for angle in (start, end):
        rad = math.radians(angle)
        x, y = center + (radius - width / 2) * math.cos(rad), center + (radius - width / 2) * math.sin(rad)
        d.ellipse((x - width / 2, y - width / 2, x + width / 2, y + width / 2), fill=255)
    tip_angle = math.radians(start)
    mid = radius - width / 2
    base_x, base_y = center + mid * math.cos(tip_angle), center + mid * math.sin(tip_angle)
    tangent = (math.sin(tip_angle), -math.cos(tip_angle))
    normal = (math.cos(tip_angle), math.sin(tip_angle))
    head, length = width * 1.35, width * 1.6
    d.polygon([
        (base_x + normal[0] * head, base_y + normal[1] * head),
        (base_x - normal[0] * head, base_y - normal[1] * head),
        (base_x + tangent[0] * length, base_y + tangent[1] * length),
    ], fill=255)
    return mask


def coin(size: int, simple: bool = False) -> tuple[Image.Image, Image.Image]:
    """Moneta w srodku: wypelnienie + ciemny wewnetrzny pierscien i pionowa kreska (jak na monecie).
    W wersji uproszczonej (male rozmiary) - wieksza moneta i sama kreska."""
    mask = Image.new("L", (size, size), 0)
    detail = Image.new("L", (size, size), 0)
    center, radius = size / 2, size * (0.17 if simple else 0.155)
    ImageDraw.Draw(mask).ellipse((center - radius, center - radius, center + radius, center + radius), fill=255)
    d = ImageDraw.Draw(detail)
    inner = radius * 0.72
    if not simple:
        d.ellipse((center - inner, center - inner, center + inner, center + inner), outline=255,
                  width=round(size * 0.018))
    bar_w, bar_h = size * (0.05 if simple else 0.032), radius * (1.0 if simple else 0.95)
    d.rounded_rectangle((center - bar_w / 2, center - bar_h / 2, center + bar_w / 2, center + bar_h / 2),
                        radius=round(bar_w / 2), fill=255)
    return mask, detail


def render(simple: bool = False) -> Image.Image:
    big = SIZE * SCALE
    base = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    background = Image.new("L", (big, big), 0)
    ImageDraw.Draw(background).rounded_rectangle((0, 0, big - 1, big - 1), radius=round(big * 0.22), fill=255)
    base.paste(diagonal_gradient(big, [DARK, DARKER]).convert("RGBA"), (0, 0), background)

    ring = ring_mask(big, simple)
    if not simple:
        glow = ring.filter(ImageFilter.GaussianBlur(big * 0.03))
        base.paste(Image.new("RGBA", (big, big), GREEN + (90,)), (0, 0), glow)
    base.paste(diagonal_gradient(big, [GREEN, LIME, YELLOW]).convert("RGBA"), (0, 0), ring)

    coin_mask, coin_detail = coin(big, simple)
    base.paste(Image.new("RGBA", (big, big), YELLOW + (255,)), (0, 0), coin_mask)
    base.paste(Image.new("RGBA", (big, big), (161, 98, 7, 255)), (0, 0), coin_detail)
    return base.resize((SIZE, SIZE), Image.LANCZOS)


def main() -> None:
    image, small = render(), render(simple=True)
    static = ROOT / "ui" / "static"
    static.mkdir(parents=True, exist_ok=True)
    image.resize((256, 256), Image.LANCZOS).save(static / "icon.png")
    small.resize((64, 64), Image.LANCZOS).save(static / "favicon.png")
    frames = [(small if size <= 40 else image).resize((size, size), Image.LANCZOS)
              for size in (256, 128, 64, 48, 40, 32, 24, 20, 16)]
    for target in (ROOT / "launcher" / "icon.ico", static / "favicon.ico"):
        frames[0].save(target, sizes=[f.size for f in frames], append_images=frames[1:])
    print("Zapisano: launcher/icon.ico, ui/static/favicon.ico, ui/static/icon.png, ui/static/favicon.png")


if __name__ == "__main__":
    main()
