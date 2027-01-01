"""pytest plugin of scripts/check.sh: a skipped test fails the run unless
its reason is expected. A package missing from the apt list would
otherwise turn tests off unnoticed (docs/check-command.md)."""
import os

import pytest

# Reasons that lie in the host, not in a missing package. Ubuntu 24.04 has
# GStreamer 1.24, which crashes on what two tests of test_tracks.py play.
# It also forbids unprivileged user namespaces; not in GitHub Actions,
# where selftest.yml allows them.
EXPECTED = ("GStreamer older than 1.28 crashes on a clip this short",)
if os.environ.get("GITHUB_ACTIONS") != "true":
    EXPECTED += ("no user namespaces here",)

_unexpected = []


def _check(report):
    # An expected failure (xfail) is reported as skipped too.
    if not report.skipped or hasattr(report, "wasxfail"):
        return
    reason = report.longrepr[2] if isinstance(report.longrepr, tuple) \
        else str(report.longrepr)
    reason = reason.removeprefix("Skipped: ")
    if reason not in EXPECTED:
        _unexpected.append(f"{report.nodeid}: {reason}")


def pytest_runtest_logreport(report):
    _check(report)


def pytest_collectreport(report):
    """A whole file, e.g. by pytest.importorskip()."""
    _check(report)


def pytest_sessionfinish(session):
    if _unexpected and session.exitstatus in (
            pytest.ExitCode.OK, pytest.ExitCode.NO_TESTS_COLLECTED):
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


def pytest_terminal_summary(terminalreporter):
    if _unexpected:
        terminalreporter.section("unexpected skips (tests/skip_guard.py)")
        for line in _unexpected:
            terminalreporter.line(line)
