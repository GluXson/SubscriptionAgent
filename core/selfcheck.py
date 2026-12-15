"""A test of every tool on every start.

- every tool in tools/scripts must have tests/tools/test_<name>.py (missing = error),
- tests run in a separate process, on fixtures and in a temporary directory (no Ollama, no network),
- a failed test of a tool with CRITICAL = True stops the program,
- a failed test of another tool disables it - main skips its stage.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field

from core.paths import paths
from core.registry import Registry, tools


@dataclass
class SelfcheckReport:
    passed: list[str] = field(default_factory=list)
    failed: dict[str, list[str]] = field(default_factory=dict)
    missing_tests: list[str] = field(default_factory=list)
    critical_failed: list[str] = field(default_factory=list)
    disabled: dict[str, str] = field(default_factory=dict)
    duration_s: float = 0.0
    log: str = ""

    @property
    def ok(self) -> bool:
        return not self.critical_failed

    def summary(self) -> str:
        lines = [f"Selfcheck: {len(self.passed)} tools OK, {len(self.failed)} failed ({self.duration_s:.1f} s)"]
        for name, problems in self.failed.items():
            kind = "CRITICAL" if name in self.critical_failed else "disabled"
            lines.append(f"  - {name} ({kind}): {problems[0] if problems else 'error'}")
        return "\n".join(lines)


def _run_pytest(test_dir) -> tuple[dict | None, str]:
    """pytest in a SEPARATE process: it does not mix up the global application state (test paths, stdout,
    and NiceGUI switches to test mode after detecting an imported pytest)."""
    out_file = paths.cache_dir("selfcheck") / "results.json"
    out_file.unlink(missing_ok=True)
    env = os.environ.copy()
    env.update({"SUBAGENT_SELFCHECK_OUT": str(out_file), "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
                "PYTHONDONTWRITEBYTECODE": "0", "PYTHONUTF8": "1"})
    command = [sys.executable, "-m", "pytest", str(test_dir), "-q", "--no-header",
               "-p", "no:cacheprovider", "-p", "no:tmpdir", "-p", "no:legacypath", "-p", "no:faulthandler",
               "-p", "core.selfcheck_plugin", "-o", "addopts="]
    try:
        result = subprocess.run(command, cwd=paths.root, env=env, capture_output=True, text=True, timeout=180,
                                errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log = result.stdout + result.stderr
    except (OSError, subprocess.SubprocessError) as error:
        return None, f"Could not run the tests: {error}"
    if not out_file.is_file():
        return None, log
    return json.loads(out_file.read_text(encoding="utf-8")), log


def run_selfcheck(registry: Registry = tools) -> SelfcheckReport:
    started = time.perf_counter()
    report = SelfcheckReport()
    test_dir = paths.tests / "tools"

    try:
        specs = registry.discover()
    except Exception as error:
        report.failed["registry"] = [str(error)]
        report.critical_failed.append("registry")
        report.duration_s = time.perf_counter() - started
        _write_log(report)
        return report

    report.missing_tests = [name for name in specs if not (test_dir / f"test_{name}.py").is_file()]
    results, report.log = _run_pytest(test_dir)

    failures: dict[str, list[str]] = dict(results["failures"]) if results else {}
    for name in report.missing_tests:
        failures.setdefault(name, []).append("The tool has no test.")
    if results is None:
        last = report.log.strip().splitlines()[-1] if report.log.strip() else "no result"
        failures["pytest"] = [f"pytest did not run the tests: {last}"]
    elif results["exitstatus"] not in (0, 1) and not failures:
        failures["pytest"] = [f"pytest exited with code {results['exitstatus']}"]

    for name, problems in failures.items():
        report.failed[name] = problems
        spec = specs.get(name)
        if spec is None or spec.critical:
            report.critical_failed.append(name)
        else:
            reason = problems[0]
            report.disabled[name] = reason
            registry.disable(name, reason)

    report.passed = [name for name in specs if name not in report.failed]
    report.duration_s = time.perf_counter() - started
    _write_log(report)
    return report


def _write_log(report: SelfcheckReport) -> None:
    paths.logs.mkdir(parents=True, exist_ok=True)
    (paths.logs / "selfcheck.log").write_text(report.summary() + "\n\n" + report.log, encoding="utf-8")
