"""Hooks called around every tool (order matters).

BEFORE   -> before run(): progress, input validation, cache read
AFTER    -> after run():  output validation, cache write, anonymisation, log, progress
ON_ERROR -> after error:  anonymisation, error log, progress
"""

from tools.hooks import cache, progress, redact, trace, validate

BEFORE = [progress.before, validate.before, cache.before]
AFTER = [validate.after, cache.after, redact.after, trace.after, progress.after]
ON_ERROR = [redact.after, trace.on_error, progress.on_error]
