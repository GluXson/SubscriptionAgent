"""The only place that knows the project directory layout.

Tools and hooks get paths through `paths.data`, `paths.cache` etc. at call
time (not as constants at import), so tests can redirect
data and cache to a temporary directory (`paths.sandbox`).
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Paths:
    root: Path = ROOT
    data: Path = ROOT / "data"
    cache: Path = ROOT / "cache"
    logs: Path = ROOT / "logs"

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def runtime(self) -> Path:
        return self.root / "runtime"

    @property
    def tests(self) -> Path:
        return self.root / "tests"

    @property
    def prompts(self) -> Path:
        return self.root / "llm" / "prompts"

    @property
    def db(self) -> Path:
        return self.data / "app.db"

    @property
    def invoices(self) -> Path:
        return self.data / "invoices"

    @property
    def user_terms(self) -> Path:
        return self.data / "terms"

    @property
    def sessions(self) -> Path:
        return self.data / "sessions"

    def cache_dir(self, name: str) -> Path:
        path = self.cache / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def traces(self) -> Path:
        return self.logs / "traces"

    def ensure(self) -> None:
        for path in (
            self.data, self.invoices, self.user_terms, self.sessions,
            self.cache, self.logs, self.traces,
        ):
            path.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def sandbox(self, base: Path):
        """Temporarily redirects data/, cache/ and logs/ (used in tests)."""
        saved = (self.data, self.cache, self.logs)
        self.data, self.cache, self.logs = base / "data", base / "cache", base / "logs"
        self.ensure()
        try:
            yield self
        finally:
            self.data, self.cache, self.logs = saved


paths = Paths()


def expand(raw: str) -> Path:
    """Expands %VARIABLES%, $VARIABLES and ~ regardless of the OS."""
    value = raw
    for name, env_value in os.environ.items():
        value = value.replace(f"%{name}%", env_value)
    return Path(os.path.expanduser(os.path.expandvars(value)))
