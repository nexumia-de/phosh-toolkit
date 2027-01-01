"""scripts/consumer_names.py: the toolkit names an app uses, read from
the source of both."""

import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import consumer_names  # noqa: E402

TOOLKIT = {
    "__init__.py": 'VERSION = "1"\n',
    "hidden.py": (
        "class Box:\n    def inside(self):\n        local = 1\n"
        "def outer():\n    nested = 2\n    def inner(): pass\n"
        "for counted in range(2):\n    pass\nwith open(__file__) as opened:\n    pass\n"
    ),
    "widgets.py": "from .weak import weakly\n\ndef spinner(): pass\n\nclass Ratio: pass\nLIMIT = 3\n",
    "weak.py": "def weakly(method): pass\n",
    "lazy.py": "def __getattr__(name): return 1\n",
    "guarded.py": "try:\n    import gi\nexcept ImportError:\n    gi = None\nif gi:\n    def late(): pass\n",
}


@pytest.fixture
def check(tmp_path):
    for name, text in TOOLKIT.items():
        path = tmp_path / "lib/phosh_toolkit" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def run(source, path="app/window.py"):
        file = tmp_path / "checkout" / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(source)
        return consumer_names.missing(tmp_path / "checkout", tmp_path / "lib")

    return run


@pytest.mark.parametrize(
    "source",
    [
        "from phosh_toolkit.widgets import spinner, Ratio, LIMIT, weakly\n",
        "from phosh_toolkit import widgets\nwidgets.spinner()\n",
        "from phosh_toolkit import widgets as w, weak\nw.Ratio\nweak.weakly\n",
        "import phosh_toolkit.widgets\nphosh_toolkit.widgets.spinner()\n",
        "import phosh_toolkit.widgets as w\nw.LIMIT\n",
        "from phosh_toolkit.lazy import anything\n",
        "from phosh_toolkit import VERSION\n",
        "import phosh_toolkit\nphosh_toolkit.VERSION.split('.')\n",
        "from phosh_toolkit.hidden import Box, outer, counted, opened\n",
        "from phosh_toolkit.guarded import late, gi\n",
        "from phosh_toolkit.widgets import *\n",
        "from phosh_toolkit import widgets\nwidgets.__name__\n",
        # The name is something else in this file.
        "from phosh_toolkit import widgets\ndef f(widgets):\n    widgets.append(1)\n",
        "from other import widgets\nwidgets.nothing\n",
        "from . import widgets\nwidgets.nothing\n",
    ],
)
def test_names_that_exist(check, source):
    assert check(source) == []


@pytest.mark.parametrize(
    "source, problem",
    [
        ("from phosh_toolkit.widgets import gone\n", "app/window.py:1: phosh_toolkit.widgets has no gone"),
        ("from phosh_toolkit.nothing import x\n", "app/window.py:1: no module phosh_toolkit.nothing"),
        ("from phosh_toolkit import nothing\n", "app/window.py:1: no module phosh_toolkit.nothing"),
        ("import phosh_toolkit.nothing\n", "app/window.py:1: no module phosh_toolkit.nothing"),
        ("from phosh_toolkit import widgets\n\nwidgets.gone()\n", "app/window.py:3: phosh_toolkit.widgets has no gone"),
        ("import phosh_toolkit.weak\n\nphosh_toolkit.weak.gone\n", "app/window.py:3: phosh_toolkit.weak has no gone"),
        ("def f():\n    from phosh_toolkit.weak import spinner\n", "app/window.py:2: phosh_toolkit.weak has no spinner"),
        # A method, a local variable and a nested function are no names of the module.
        ("from phosh_toolkit.hidden import inside\n", "app/window.py:1: phosh_toolkit.hidden has no inside"),
        ("from phosh_toolkit.hidden import local\n", "app/window.py:1: phosh_toolkit.hidden has no local"),
        ("from phosh_toolkit.hidden import nested\n", "app/window.py:1: phosh_toolkit.hidden has no nested"),
        ("from phosh_toolkit.hidden import inner\n", "app/window.py:1: phosh_toolkit.hidden has no inner"),
        ("from phosh_toolkit import GONE\n", "app/window.py:1: no module phosh_toolkit.GONE"),
    ],
)
def test_names_that_are_missing(check, source, problem):
    assert check(source) == [problem]


@pytest.mark.parametrize("folder", ["toolkit/lib", ".phosh-toolkit/tests", ".venv/x", ".git/hooks"])
def test_the_fetched_toolkit_and_environments_are_not_the_app(check, folder):
    assert check("from phosh_toolkit.nothing import x\n", f"{folder}/file.py") == []


def test_two_names_of_a_missing_module_are_one_finding(check):
    assert check("from phosh_toolkit.nothing import one, two\n") == [
        "app/window.py:1: no module phosh_toolkit.nothing"
    ]


def test_a_file_that_does_not_parse_is_left_out(check):
    assert check("from phosh_toolkit.nothing import (\n") == []


def test_the_command_fails_when_a_name_is_missing(check, tmp_path):
    check("from phosh_toolkit.widgets import gone\n")
    command = [sys.executable, str(ROOT / "scripts/consumer_names.py"), str(tmp_path / "checkout")]
    result = subprocess.run([*command, str(tmp_path / "lib")], capture_output=True, text=True)
    assert result.returncode == 1
    assert "names: app/window.py:1: phosh_toolkit.widgets has no gone" in result.stdout
    assert subprocess.run(command, capture_output=True).returncode == 2


def test_the_toolkit_own_tests_use_only_names_it_has():
    """The checker against real code: the toolkit's tests as the app."""
    assert consumer_names.missing(ROOT / "tests", ROOT / "lib") == []
