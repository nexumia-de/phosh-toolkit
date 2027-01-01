#!/usr/bin/env python3
"""Does every phosh_toolkit name an app uses exist in a toolkit checkout?

Usage: consumer_names.py APP-DIR TOOLKIT-LIB

Reads the app's Python files and the modules in TOOLKIT-LIB/phosh_toolkit
without importing either, so it needs no GTK and runs no app code. Found
are a module that is not there, a name in "from phosh_toolkit.x import
name" that x does not define, and an attribute "x.name" of a module
imported whole. Part of scripts/check-consumers.sh
(docs/consumer-check.md). Exit status 1 when a name is missing.
"""

import ast
import sys
from pathlib import Path

PACKAGE = "phosh_toolkit"
# Not the app's own code: the toolkit it fetched, caches, environments.
SKIPPED = {".git", ".phosh-toolkit", "toolkit", "node_modules", "__pycache__", ".venv", "venv"}


def module_level(body):
    """The nodes a module runs at import: not the bodies of its functions
    and classes, whose names are not the module's."""
    for node in body:
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            continue
        for child in ast.iter_child_nodes(node):
            yield from module_level([child])


def names_of(path):
    """The names a module defines at import, or None when it may define any."""
    names = set()
    try:
        tree = ast.parse(path.read_text(), str(path))
    except SyntaxError:
        return None  # broken, or for a newer Python: the app's check tells
    for node in module_level(tree.body):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(node.name)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            names.add(node.id)
        elif isinstance(node, ast.Import | ast.ImportFrom):
            if any(alias.name == "*" for alias in node.names):
                return None
            names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("globals", "setattr"):
            return None
    if "__getattr__" in names:
        return None
    return names


class Toolkit:
    def __init__(self, lib):
        self.folder = Path(lib) / PACKAGE
        self.cache = {}

    def module(self, name):
        """(exists, names) of phosh_toolkit.<name>."""
        if name not in self.cache:
            path = self.folder / f"{name}.py"
            package = self.folder / name / "__init__.py"
            if path.is_file():
                self.cache[name] = (True, names_of(path))
            elif package.is_file():
                self.cache[name] = (True, None)
            else:
                self.cache[name] = (False, None)
        return self.cache[name]

    def has(self, module, name):
        exists, names = self.module(module)
        return exists and (names is None or name in names)

    def own(self, name):
        """Is this a name of the package itself, as VERSION is?"""
        path = self.folder / "__init__.py"
        if "" not in self.cache:
            self.cache[""] = names_of(path) if path.is_file() else set()
        return self.cache[""] is None or name in self.cache[""]


def uses(tree):
    """(line, module, name or None) for every use of the toolkit in a file."""
    aliases = {}
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            parts = node.module.split(".")
            if parts[0] != PACKAGE:
                continue
            for alias in node.names:
                if len(parts) == 1:
                    found.append((node.lineno, alias.name, None))
                    aliases[alias.asname or alias.name] = alias.name
                else:
                    found.append((node.lineno, parts[1], None if alias.name == "*" else alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if parts[0] == PACKAGE and len(parts) > 1:
                    found.append((node.lineno, parts[1], None))
                    if alias.asname:
                        aliases[alias.asname] = parts[1]
    # A name the file also binds itself may be something else there.
    for name in rebound(tree):
        aliases.pop(name, None)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        value = node.value
        if isinstance(value, ast.Name) and value.id in aliases:
            found.append((node.lineno, aliases[value.id], node.attr))
        elif (
            isinstance(value, ast.Attribute)
            and isinstance(value.value, ast.Name)
            and value.value.id == PACKAGE
        ):
            found.append((node.lineno, value.attr, node.attr))
    return found


def rebound(tree):
    """The names a file assigns or takes as an argument."""
    bound = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            bound.add(node.id)
        elif isinstance(node, ast.arg):
            bound.add(node.arg)
    return bound


def app_files(app):
    for path in sorted(Path(app).rglob("*.py")):
        if not SKIPPED.intersection(path.relative_to(app).parts):
            yield path


def missing(app, lib):
    toolkit = Toolkit(lib)
    problems = []
    for path in app_files(app):
        try:
            tree = ast.parse(path.read_text(), str(path))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for line, module, name in sorted(set(uses(tree))):
            where = f"{path.relative_to(app)}:{line}"
            if not toolkit.module(module)[0]:
                if not toolkit.own(module):
                    problems.append(f"{where}: no module {PACKAGE}.{module}")
            elif name and not name.startswith("__") and not toolkit.has(module, name):
                problems.append(f"{where}: {PACKAGE}.{module} has no {name}")
    # Two names of one missing module are one finding.
    return list(dict.fromkeys(problems))


def main(argv):
    if len(argv) != 3:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 2
    problems = missing(argv[1], argv[2])
    for problem in problems:
        print(f"names: {problem}")
    print(f"names: {len(problems)} missing in {argv[2]}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
