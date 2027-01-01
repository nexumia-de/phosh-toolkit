#!/usr/bin/env python3
"""Say when an app pins phosh-toolkit at different refs.

Usage, in the app repository: check_pins.py [--strict] [MANIFEST...]

An app names the toolkit in up to five places, each updated by another
bot or by hand (docs/toolkit-usage.md, "Pinning the toolkit"):

    workflows    uses: …/phosh-toolkit/.github/workflows/<file>@<commit>
    checkouts    `ref:` of a workflow step with `repository: …/phosh-toolkit`
    manifest     the module `phosh-toolkit`, `commit:` of its git source
    submodule    a git submodule whose URL is the toolkit's, as staged
    pre-commit   `rev:` of the toolkit in .pre-commit-config.yaml

They should be the same commit: otherwise CI runs the scripts of one
toolkit version while the app ships the package of another. A place the
app does not have is left out. A place that names a branch or a tag
instead of a commit (`@main`), or a checkout without `ref:`, counts as
different from every commit; a `ref:` that is an expression (`${{ … }}`)
is known only to the run and left out.
Differences are printed as warnings and the exit status stays 0; with
--strict it is 1.

Standard library only, so the Precheck job runs it without installing
anything.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

TOOLKIT = r"[\w.-]+/phosh-toolkit"
# What may follow a value on its line.
END = r"\s*(?:\s#.*)?$"


def checkout_ref(lines, index):
    """(line number, ref) of the checkout whose `repository:` is on line
    `index`: the `ref:` beside it, "(default)" without one."""
    def indent(line):
        return len(line) - len(line.lstrip())

    def beside():
        """The lines of the same mapping, above and below."""
        for numbers in (range(index, -1, -1), range(index + 1, len(lines))):
            for number in numbers:
                line = lines[number]
                if not line.strip() or line.lstrip().startswith("#"):
                    continue
                if indent(line) < indent(lines[index]):
                    break
                if indent(line) == indent(lines[index]):
                    yield number, line

    for number, line in beside():
        match = re.match(rf"\s*ref:\s*['\"]?(.+?)['\"]?{END}", line)
        if match:
            return number + 1, match[1]
    return index + 1, "(default)"


def workflows(root):
    """{place: ref} of every `uses:` of a toolkit workflow or action and
    every checkout of the toolkit: one entry per line, so two of them in
    one file are both compared."""
    found = {}
    for path in sorted((root / ".github" / "workflows").glob("*.y*ml")):
        lines = path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, 1):
            match = re.match(
                rf"\s*-?\s*uses:\s*['\"]?{TOOLKIT}/[^@\s]+@([^\s'\"#]+)",
                line)
            if match:
                found[f".github/workflows/{path.name}:{number}"] = match[1]
            elif re.match(rf"\s*repository:\s*['\"]?{TOOLKIT}['\"]?{END}",
                          line):
                place, ref = checkout_ref(lines, number - 1)
                if "${{" not in ref:
                    found[f".github/workflows/{path.name}:{place}"] = ref
    return found


def manifest(path):
    """The `commit:` of the module `phosh-toolkit` in a YAML manifest;
    without one its `tag:` or `branch:`; None without the module. Read by
    its lines, like examples/check.sh: no YAML parser in the standard
    library."""
    inside = False
    other = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(rf"\s*-\s*name:\s*['\"]?phosh-toolkit['\"]?{END}", line):
            inside = True
        elif inside and re.match(r"\s*-\s*name:", line):
            break
        elif inside:
            match = re.match(
                r"\s*(commit|tag|branch):\s*['\"]?([^\s'\"#]+)", line)
            if match and match[1] == "commit":
                return match[2]
            if match:
                other = other or match[2]
    return other


def submodules(root):
    """{place: commit} of the submodules that are the toolkit, from the
    index: before a commit that moves one, the new commit counts."""
    path = root / ".gitmodules"
    if not path.is_file():
        return {}
    found = {}
    for block in re.split(r"^\[submodule ", path.read_text(encoding="utf-8"),
                          flags=re.M)[1:]:
        where = re.search(r"^\s*path\s*=\s*(\S+)", block, re.M)
        url = re.search(r"^\s*url\s*=\s*(\S+)", block, re.M)
        if not where or not url or \
                not re.search(r"/phosh-toolkit(\.git)?/?$", url[1]):
            continue
        entry = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--stage", "--", where[1]],
            capture_output=True, text=True).stdout.split()
        if len(entry) >= 2 and entry[0] == "160000":
            found[f"submodule {where[1]}"] = entry[1]
    return found


def pre_commit(root):
    """The toolkit's `rev:` in .pre-commit-config.yaml, or None."""
    path = root / ".pre-commit-config.yaml"
    if not path.is_file():
        return None
    match = re.search(
        r"^\s*-\s*repo:\s*\S*/phosh-toolkit(?:\.git)?/?['\"]?"
        r"[ \t]*(?:[ \t]#.*)?\n"
        r"(?:\s*#.*\n)*\s*rev:\s*['\"]?([^\s'\"#]+)",
        path.read_text(encoding="utf-8"), re.M)
    return match[1] if match else None


def pins(root, manifests):
    found = dict(workflows(root))
    for path in manifests:
        commit = manifest(path) if path.is_file() else None
        if commit:
            found[f"{path.name} (module phosh-toolkit)"] = commit
    found.update(submodules(root))
    commit = pre_commit(root)
    if commit:
        found[".pre-commit-config.yaml"] = commit
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=".",
                        help="app repository root (default: .)")
    parser.add_argument("--strict", action="store_true",
                        help="exit status 1 when the pins differ")
    parser.add_argument("manifests", nargs="*", metavar="MANIFEST",
                        help="Flatpak manifests (default: *.yml in the root)")
    args = parser.parse_args(argv)
    root = Path(args.root)
    manifests = [root / m for m in args.manifests] or sorted(root.glob("*.yml"))
    found = pins(root, manifests)
    if len(set(found.values())) <= 1:
        print(f"check-pins: {len(found)} pin(s) of phosh-toolkit, "
              "all at the same ref.")
        return 0
    lines = [f"{ref[:12]:12}  {place}" for place, ref in found.items()]
    message = ("phosh-toolkit is pinned at different refs; move them "
               "together (phosh-toolkit docs/toolkit-usage.md, "
               "\"Pinning the toolkit\"):\n  " + "\n  ".join(lines))
    if os.environ.get("GITHUB_ACTIONS") == "true":
        kind = "error" if args.strict else "warning"
        print(f"::{kind}::" + message.replace("\n", "%0A"))
    else:
        print(("error: " if args.strict else "warning: ") + message,
              file=sys.stderr)
    return 1 if args.strict else 0


if __name__ == "__main__":
    sys.exit(main())
