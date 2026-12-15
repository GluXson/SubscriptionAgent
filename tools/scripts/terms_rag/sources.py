"""Where terms of service come from: passed documents, data/terms/<name>.*, the catalog page."""

from __future__ import annotations

import hashlib
import re
from html.parser import HTMLParser
from pathlib import Path

import requests
from pydantic import BaseModel

from core.catalog import load_catalog
from core.paths import paths
from core.textutil import fold


class TermsDocument(BaseModel):
    subscription: str
    text: str
    source: str


def slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", fold(name)).strip("_")


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "header"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip += 1
        elif tag in {"p", "li", "h1", "h2", "h3", "h4", "br", "div", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts)
    return re.sub(r"\n\s*\n+", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def _read_file(path: Path) -> str:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)
    if path.suffix.lower() in {".html", ".htm"}:
        return html_to_text(path.read_text(encoding="utf-8", errors="ignore"))
    return path.read_text(encoding="utf-8", errors="ignore")


def from_user_folder(name: str) -> TermsDocument | None:
    for path in sorted(paths.user_terms.glob(f"{slug(name)}.*")):
        text = _read_file(path)
        if text.strip():
            return TermsDocument(subscription=name, text=text, source=f"file {path.name}")
    return None


def from_catalog_url(name: str, service_id: str | None) -> TermsDocument | None:
    service = next((s for s in load_catalog() if s.id == service_id), None)
    if service is None or not service.terms_url:
        return None
    cache = paths.cache_dir("terms_raw") / f"{hashlib.sha256(service.terms_url.encode()).hexdigest()[:16]}.txt"
    if cache.is_file():
        text = cache.read_text(encoding="utf-8")
    else:
        response = requests.get(service.terms_url, timeout=20, headers={"Accept-Language": "pl,en;q=0.8"})
        response.raise_for_status()
        text = html_to_text(response.text)
        cache.write_text(text, encoding="utf-8")
    if len(text) < 500:
        return None
    return TermsDocument(subscription=name, text=text, source=service.terms_url)
