"""Suite-wide hang guard.

A broken executor or drain can block a test forever (mutation testing produces
exactly such code). Ending the process makes the hang a prompt failure.
"""

import faulthandler

import pytest

HANG_LIMIT_SECONDS = 20.0


@pytest.fixture(autouse=True)
def _fail_on_hang():
    faulthandler.dump_traceback_later(HANG_LIMIT_SECONDS, exit=True)
    yield
    faulthandler.cancel_dump_traceback_later()
