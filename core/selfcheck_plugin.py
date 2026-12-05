"""Plugin pytest uruchamiany w osobnym procesie selfchecku: zapisuje wyniki per plik testu do JSON."""

from __future__ import annotations

import json
import os


def _message(text: str) -> str:
    lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
    errors = [line[1:].strip() for line in lines if line.startswith("E ")]
    return errors[0] if errors else (lines[-1] if lines else "blad")


def _tool(nodeid: str) -> str:
    file = nodeid.split("::")[0].replace("\\", "/").rsplit("/", 1)[-1]
    return file.removeprefix("test_").removesuffix(".py")


_results: dict = {"failures": {}, "seen": []}


def pytest_runtest_logreport(report) -> None:
    tool = _tool(report.nodeid)
    if tool not in _results["seen"]:
        _results["seen"].append(tool)
    if report.failed:
        test = report.nodeid.split("::")[-1]
        _results["failures"].setdefault(tool, []).append(f"{test}: {_message(report.longreprtext)}")


def pytest_collectreport(report) -> None:
    if report.failed and report.nodeid:
        tool = _tool(report.nodeid)
        _results["failures"].setdefault(tool, []).append(f"Blad importu testu: {_message(report.longreprtext)}")


def pytest_sessionfinish(session, exitstatus) -> None:
    path = os.environ.get("SUBAGENT_SELFCHECK_OUT")
    if path:
        with open(path, "w", encoding="utf-8") as out:
            json.dump({**_results, "exitstatus": int(exitstatus)}, out, ensure_ascii=False)
