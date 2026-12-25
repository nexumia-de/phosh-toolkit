"""Keyring.read and Keyring.clear against a real gnome-keyring whose login
keyring was never unlocked since the daemon started. Locking it with the
D-Bus method Lock is another state: the daemon then still knows every
attribute (#172)."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("keyring_session.py")
LIB = Path(__file__).resolve().parents[2] / "lib"


def session(home, step):
    """One step of keyring_session.py with its own bus and daemon."""
    runtime = home / f"run-{step}"
    runtime.mkdir(mode=0o700)
    run = subprocess.run(
        ["dbus-run-session", "--", sys.executable, str(SCRIPT), step],
        env={**os.environ, "HOME": str(home), "PYTHONPATH": str(LIB),
             "XDG_DATA_HOME": str(home / "data"),
             "XDG_RUNTIME_DIR": str(runtime)},
        capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    return json.loads(run.stdout)


@pytest.fixture
def home(tmp_path):
    assert session(tmp_path, "store") == {"stored": True}
    return tmp_path


def test_dismissed_prompt_of_a_never_unlocked_keyring_is_unavailable(home):
    result = session(home, "dismissed")
    assert result["token"] == "unavailable: the entry is locked"
    assert result["prompted"]


def test_dismissed_prompt_of_a_keyring_locked_again_is_unavailable(home):
    result = session(home, "relocked")
    assert result["token"] == "unavailable: the entry is locked"
    assert result["prompted"]
    assert result["kind of another app"] is None


def test_answered_prompt_of_a_never_unlocked_keyring_gives_the_secret(home):
    result = session(home, "answered")
    assert result["token"] == "own secret"
    assert result["prompted"]


def test_never_unlocked_keyring_without_the_entry_is_asked_for_nothing(home):
    """Another app's entry of the same kind is not taken for this app's."""
    result = session(home, "dismissed")
    assert result["none"] is None
    assert result["kind of another app"] is None
    assert not result["prompted for nothing"]


@pytest.mark.parametrize("step", ["clear", "clear-relocked"])
def test_clear_reports_the_entry_of_a_locked_keyring(home, step):
    """libsecret leaves it without an error and without a prompt."""
    assert session(home, step) == {
        "none": True, "kind of another app": True,
        "locked": False, "prompted": False, "left": "own secret",
        "unlocked": True, "after": None,
        "other apps": ["other secret", "other password"]}
