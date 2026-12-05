"""Izolacja testow tooli.

Kazdy test:
- pracuje na tymczasowych data/, cache/ i logs/ (prawdziwe dane uzytkownika sa nietykalne),
- domyslnie nie ma modelu (sprawdzamy sciezki awaryjne),
- moze poprosic o `fake_llm`, ktory odtwarza ustalone odpowiedzi zamiast Ollamy.

Katalogi tymczasowe sa w cache/selfcheck zamiast tmp_path pytesta: bez dowiazan
"pytest-current", ktorych sprzatanie na Windows konczylo sie WinError 5.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path

import pytest
from _helpers import FakeLLM

from core.paths import paths
from llm import client as llm_client

TEMP_ROOT = paths.root / "cache" / "selfcheck"


@pytest.fixture(autouse=True)
def sandbox():
    TEMP_ROOT.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="test_", dir=TEMP_ROOT))
    try:
        with paths.sandbox(base):
            yield base
    finally:
        shutil.rmtree(base, ignore_errors=True)


@pytest.fixture(autouse=True)
def no_llm():
    previous = llm_client.get_client()
    llm_client.set_client(None)
    yield
    llm_client.set_client(previous)


@pytest.fixture
def fake_llm(no_llm) -> FakeLLM:
    fake = FakeLLM()
    llm_client.set_client(fake)
    return fake
