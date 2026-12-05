"""Hooki wywolywane wokol kazdego toola (kolejnosc ma znaczenie).

BEFORE   -> przed run(): postep, walidacja wejscia, odczyt cache
AFTER    -> po run():    walidacja wyjscia, zapis cache, anonimizacja, log, postep
ON_ERROR -> po bledzie:  anonimizacja, log bledu, postep
"""

from tools.hooks import cache, progress, redact, trace, validate

BEFORE = [progress.before, validate.before, cache.before]
AFTER = [validate.after, cache.after, redact.after, trace.after, progress.after]
ON_ERROR = [redact.after, trace.on_error, progress.on_error]
