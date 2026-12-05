"""Dane wersji demo przechodza przez prawdziwe toole i daja zawsze ten sam, sensowny wynik.

Uruchamianie: python -m pytest tests/core/test_demo.py
"""

from __future__ import annotations

import tempfile
from datetime import datetime, timezone
from pathlib import Path

from core.paths import paths
from demo import data
from tools.scripts import detect_subscriptions, merge_subscriptions, usage_stats
from ui.components.forms import PERIODS

NOW = datetime(2026, 12, 5, 18, 0, tzinfo=timezone.utc)


def detection():
    visits = data.history_visits(NOW)
    usage = usage_stats.run(usage_stats.Input(visits=visits, now=NOW)).domains
    return usage, detect_subscriptions.run(detect_subscriptions.Input(usage=usage, max_llm=0))


def test_history_is_repeatable_and_ends_today():
    first, second = data.history_visits(NOW), data.history_visits(NOW)
    assert first == second
    assert max(v.ts for v in first) <= NOW
    assert all(v.ts.tzinfo is not None for v in first)


def test_history_detects_services_without_model():
    usage, result = detection()
    assert [s.name for s in result.confirmed] == ["Netflix", "HBO Max", "Disney+", "Tidal"]
    assert {c.service_id for c in result.uncertain} == {"spotify", "youtube_premium", "allegro_smart", "apple"}
    by_key = {u.key: u for u in usage}
    assert by_key["netflix.com"].days_since_last_use == 1
    assert by_key["disneyplus.com"].days_since_last_use == 41
    assert by_key["tidal.com"].days_since_last_use == 63
    assert all(u.rare for u in usage if u.key not in {
        "netflix.com", "hbomax.com", "disneyplus.com", "tidal.com", "spotify.com", "youtube.com", "apple.com",
        "allegro.pl"})


def test_statement_fills_prices_and_adds_new_items():
    _, result = detection()
    found, warnings = data.statement_subscriptions()
    merged = merge_subscriptions.run(merge_subscriptions.Input(current=result.confirmed, new=found))
    assert sorted(merged.merged) == ["Disney+", "HBO Max", "Netflix", "Tidal"]
    assert "Spotify (drugie konto)" in merged.added
    assert all(s.price for s in merged.subscriptions)
    assert len(warnings) == 4


def test_manual_rows_are_complete():
    rows = data.manual_rows()
    assert 2 <= len(rows) <= 3
    assert all(r.complete and r.period in PERIODS for r in rows)


def test_statement_pdf_and_previews():
    assert data.STATEMENT.is_file()
    with tempfile.TemporaryDirectory() as base, paths.sandbox(Path(base)):
        pages = data.statement_pages(width=300)
        assert len(pages) == data.STATEMENT_PAGES
        assert all(p.is_file() and p.stat().st_size > 0 for p in pages)
