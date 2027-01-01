"""scripts/runtime-test/keep_icons.py on the host's GTK. The crash it
prevents needs the GTK of the runtime and seconds of luck
(docs/runtime-tests.md); tested here is what prevents it: that no icon is
freed."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGINS = Path(__file__).resolve().parents[2] / "scripts/runtime-test"

# 200 px: GTK itself keeps small icons for a while.
SUITE = """
import os
import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, Gtk

def test_an_icon_is_dropped():
    theme = Gtk.IconTheme.get_for_display(Gdk.Display.get_default())
    icon = theme.lookup_icon("image-missing", None, 200, 1, Gtk.TextDirection.LTR, 0)
    freed = []
    icon.weak_ref(freed.append, "freed")
    del icon
    print("icon", *freed or ["kept"])
"""


@pytest.fixture
def suite(tmp_path):
    (tmp_path / "test_app.py").write_text(SUITE)

    def suite(*plugins):
        options = [part for plugin in plugins for part in ("-p", plugin)]
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-s", *options],
            cwd=tmp_path, env={**os.environ, "PYTHONPATH": str(PLUGINS)},
            capture_output=True, text=True, timeout=60)

    return suite


def test_a_dropped_icon_is_kept(suite):
    result = suite("keep_icons")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "icon kept\n" in result.stdout
    assert "keep_icons:" not in result.stdout


def test_without_the_plugin_it_is_freed(suite):
    """Otherwise the test above would prove nothing."""
    result = suite()
    assert result.returncode == 0, result.stdout + result.stderr
    assert "icon freed\n" in result.stdout
