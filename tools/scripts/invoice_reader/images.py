"""Przygotowanie obrazow dla modelu wizyjnego: PDF -> strony, zdjecia z telefonu, dlugie zrzuty ekranu."""

from __future__ import annotations

import base64
import io
from pathlib import Path

from PIL import Image, ImageOps

PDF_SUFFIXES = {".pdf"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".jpe", ".webp", ".heic", ".heif", ".bmp", ".gif", ".tif", ".tiff"}
MAX_SIDE = 1600
TALL_RATIO = 2.2
TILE_RATIO = 1.5
TILE_OVERLAP = 0.1


def _register_heif() -> None:
    try:
        import pillow_heif

        pillow_heif.register_heif_opener()
    except ImportError:
        pass


_register_heif()


def flatten(image: Image.Image) -> Image.Image:
    """Obrot wg EXIF (zdjecia z telefonu) i RGB na bialym tle (PNG z przezroczystoscia)."""
    image = ImageOps.exif_transpose(image)
    if image.mode in ("RGBA", "LA", "P"):
        image = image.convert("RGBA")
        background = Image.new("RGB", image.size, "white")
        background.paste(image, mask=image.getchannel("A"))
        return background
    return image.convert("RGB")


def shrink(image: Image.Image, max_side: int = MAX_SIDE) -> Image.Image:
    if max(image.size) <= max_side:
        return image
    image = image.copy()
    image.thumbnail((max_side, max_side), Image.LANCZOS)
    return image


def tiles(image: Image.Image) -> list[Image.Image]:
    """Dlugi zrzut ekranu -> nakladajace sie fragmenty, zeby tekst nie byl za maly."""
    width, height = image.size
    if height / width <= TALL_RATIO:
        return [shrink(image)]
    tile_h = int(width * TILE_RATIO)
    step = int(tile_h * (1 - TILE_OVERLAP))
    parts = []
    top = 0
    while True:
        bottom = min(top + tile_h, height)
        parts.append(shrink(image.crop((0, top, width, bottom))))
        if bottom >= height:
            break
        top += step
    return parts


def load_image(path: Path) -> Image.Image:
    with Image.open(path) as image:
        image.seek(0)
        return flatten(image)


def pdf_pages(path: Path, max_pages: int = 3, scale: float = 2.0) -> list[Image.Image]:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(str(path))
    try:
        count = min(len(document), max_pages)
        return [shrink(document[i].render(scale=scale).to_pil().convert("RGB")) for i in range(count)]
    finally:
        document.close()


def pdf_page_texts(path: Path, max_pages: int = 3) -> list[str]:
    """Warstwa tekstowa kazdej strony (pusta lista dla skanow i blednych PDF)."""
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        return [(page.extract_text() or "") for page in reader.pages[:max_pages]]
    except Exception:
        return []


def pdf_text(path: Path, max_pages: int = 3) -> str:
    return "\n".join(pdf_page_texts(path, max_pages))


def to_base64(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return base64.b64encode(buffer.getvalue()).decode("ascii")
