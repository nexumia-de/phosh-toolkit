"""tests/skip_guard.py: scripts/check.sh fails on an unexpected skip."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent


@pytest.fixture
def run(tmp_path):
    def call(text, actions="false"):
        (tmp_path / "test_x.py").write_text("import pytest\n" + text)
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "skip_guard", str(tmp_path)],
            cwd=tmp_path, capture_output=True, text=True,
            env={**os.environ, "PYTHONPATH": str(TESTS),
                 "GITHUB_ACTIONS": actions})
    return call


@pytest.mark.parametrize("text, reason", [
    ("def test_a(): pass\n"
     "@pytest.mark.skipif(True, reason='GStreamer lacks x')\n"
     "def test_b(): pass\n", "test_b: GStreamer lacks x"),
    ("def test_a(): pytest.skip('no tool')\n", "test_a: no tool"),
    ("pytest.importorskip('no_such_module')\n"
     "def test_a(): pass\n", "could not import 'no_such_module'"),
])
def test_an_unexpected_skip_fails_and_is_named(run, text, reason):
    result = run(text)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "unexpected skips" in result.stdout and reason in result.stdout


@pytest.mark.parametrize("text", [
    "def test_a(): pass\n",
    "def test_a(): pytest.skip('no user namespaces here')\n",
    "@pytest.mark.xfail\ndef test_a(): assert False\n",
])
def test_passed_expected_skips_and_xfail_pass(run, text):
    result = run(text)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "unexpected skips" not in result.stdout


def test_an_old_gstreamer_is_expected_everywhere(run):
    """The reason is the one test_tracks.py gives."""
    reason = "GStreamer older than 1.28 crashes on a clip this short"
    assert reason in (TESTS / "lib" / "test_tracks.py").read_text()
    for actions in ("true", "false"):
        result = run(f"def test_a(): pytest.skip('{reason}')\n", actions)
        assert result.returncode == 0, result.stdout + result.stderr


def test_missing_namespaces_are_not_expected_in_github_actions(run):
    result = run("def test_a(): pytest.skip('no user namespaces here')\n",
                 actions="true")
    assert result.returncode == 1, result.stdout + result.stderr
    assert "test_a: no user namespaces here" in result.stdout


def test_both_jobs_use_the_guard():
    text = (TESTS.parent / "scripts" / "check.sh").read_text()
    assert text.count("-m pytest") == text.count("-m pytest -p skip_guard") == 2
