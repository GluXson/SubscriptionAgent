"""Usability test of the whole flow (from consent to history to the result).

Empty for now. Target: a substituted `chat` answering from a script + FakeLLM,
running `main.pipeline(...)` and checking the final variants.
It is not run at application start (the selfcheck covers only tests/tools).
"""

import pytest


@pytest.mark.skip(reason="Usability test - to be completed.")
def test_full_flow():
    pass
