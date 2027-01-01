"""pytest plugin of scripts/test-in-runtime.sh: says at the end which
phosh_toolkit the tests ran with. With RUNTIME_TEST_TOOLKIT (the option
--toolkit) that one is imported here, before anything of the app is, and
the run fails if the tests had another one (docs/runtime-tests.md)."""
import os
import sys
from pathlib import Path

import pytest

_wanted = os.environ.get("RUNTIME_TEST_TOOLKIT")
if _wanted:
    # In front of the app's "pythonpath", which pytest 9 has put before
    # PYTHONPATH by now (older ones do it after loading plugins).
    sys.path.insert(0, str(Path(_wanted).parent))
    import phosh_toolkit  # noqa: F401


def _used():
    module = sys.modules.get("phosh_toolkit")
    return str(Path(module.__file__).parent) if module else None


def _is_another():
    return bool(_wanted) and (
        _used() is None or not os.path.samefile(_used(), _wanted))


# First: the terminal prints the summary inside its own sessionfinish and
# takes the exit status from before.
@pytest.hookimpl(tryfirst=True)
def pytest_sessionfinish(session):
    if _is_another() and session.exitstatus in (
            pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    terminalreporter.write_line(f"phosh_toolkit: {_used() or 'not imported'}")
    if _is_another():
        terminalreporter.write_line(
            f"ERROR: the tests should have run with {_wanted}", red=True)
