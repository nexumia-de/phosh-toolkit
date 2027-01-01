"""The names apps import from a module that only passes them on. Nothing
in the module uses them, so only a lint comment keeps them there: this
test fails when one goes, or when a new one is not listed here
(docs/shared-connection.md, "Names apps import")."""
import ast
import importlib
from pathlib import Path

import pytest

import phosh_toolkit

# module: names it passes on to apps.
PASSED_ON = {
    "connection_form": {"describe_error"},
    "downloads": {"ERROR", "FILE", "FOLDER", "TARGET"},
    "http": {"origin"},
    "proxy": {"redact"},
    "uploads": {"CANCELLED", "EXISTS", "SIZE", "SOURCE", "TARGET",
                "UploadError"},
    "widgets": {"weakly"},
}

PACKAGE = Path(phosh_toolkit.__file__).parent


def _marked(path):
    """Names a module imports at its top level with `noqa: F401`."""
    text = path.read_text()
    lines = text.splitlines()
    names = set()
    for node in ast.parse(text).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)) and \
                "F401" in lines[node.lineno - 1]:
            names |= {alias.asname or alias.name for alias in node.names}
    return names


@pytest.mark.parametrize("module", sorted(PASSED_ON))
def test_passed_on_names_are_there(module):
    loaded = importlib.import_module(f"phosh_toolkit.{module}")
    for name in PASSED_ON[module]:
        assert hasattr(loaded, name), f"{module}.{name} is gone"
    declared = getattr(loaded, "__all__", None)
    if declared is not None:
        assert PASSED_ON[module] <= set(declared)


def test_every_passed_on_name_is_listed():
    found = {path.stem: _marked(path) for path in PACKAGE.glob("*.py")}
    assert {module: names for module, names in found.items() if names} \
        == PASSED_ON


def test_all_names_exist():
    for path in PACKAGE.glob("*.py"):
        loaded = importlib.import_module(f"phosh_toolkit.{path.stem}") \
            if "__all__" in path.read_text() else None
        for name in getattr(loaded, "__all__", ()):
            assert hasattr(loaded, name), f"{path.stem}.{name}"
