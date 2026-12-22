#!/usr/bin/env python3
"""Refuse an update commit that changes more than the checker may change.

Usage, in the repository: check_update.py BASE COMMIT MANIFEST

flatpak-external-data-checker edits the manifest, the module and source
files it includes, the app's AppStream file next to it and submodule pins.
Which files those are is read from BASE, never from COMMIT.
"""

import json
import posixpath
import re
import subprocess
import sys

import yaml

SUFFIXES = (".json", ".yml", ".yaml")
SUBMODULE = "160000"
FILES = ("100644", "100755")


def git(*args):
    return subprocess.run(["git", *args], check=True, capture_output=True,
                          ).stdout.decode("utf-8", "surrogateescape")


def parse(path, text):
    if path.endswith(".json"):
        # Flatpak (json-glib) allows /* */ and // comments in JSON manifests.
        text = re.sub(r'("(?:\\.|[^"\\])*")|/\*.*?\*/|//[^\n]*',
                      lambda m: m[1] or "", text, flags=re.S)
        return json.loads(text, strict=False)
    return yaml.safe_load(text)


def includes(node):
    """Files named in "modules" and "sources" lists, at any depth."""
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("modules", "sources") and isinstance(value, list):
                yield from (item for item in value
                            if isinstance(item, str) and item.endswith(SUFFIXES))
            yield from includes(value)
    elif isinstance(node, list):
        for item in node:
            yield from includes(item)


def allowed_files(base, manifest):
    manifest = posixpath.normpath(manifest)
    allowed, queue = set(), [manifest]
    while queue:
        path = queue.pop()
        if path in allowed:
            continue
        try:
            text = git("show", f"{base}:{path}")
        except subprocess.CalledProcessError:
            continue  # in a submodule, or generated at build time
        allowed.add(path)
        try:
            data = parse(path, text)
        except (ValueError, yaml.YAMLError):
            # Unreadable here: the files it includes stay refused.
            continue
        queue += [posixpath.normpath(posixpath.join(posixpath.dirname(path), name))
                  for name in includes(data)]
        if path == manifest and isinstance(data, dict):
            app_id = data.get("app-id") or data.get("id")
            allowed.update(
                posixpath.join(posixpath.dirname(path), f"{app_id}.{kind}.xml")
                for kind in ("metainfo", "appdata"))
    return allowed


def problem(base, commit, manifest):
    fields = git("diff", "--raw", "-z", "--no-renames", base, commit).split("\0")[:-1]
    if not fields:
        return "The commit changes nothing."
    changes = list(zip(fields[::2], fields[1::2]))
    # Checked before any path is printed: the runner reads "::" lines of
    # the log as commands.
    if any("::" in path or not path.isprintable() for _, path in changes):
        return "Refusing to publish: a changed path has control characters or '::'."
    allowed = allowed_files(base, manifest)
    for meta, path in changes:
        old, new, _, _, status = meta.lstrip(":").split()
        if status != "M" or old != new or new not in (*FILES, SUBMODULE):
            return (f"Refusing to publish: {path} is added, deleted or retyped "
                    f"({status} {old} {new}).")
        if path.startswith(".github/") or path == ".gitmodules" or (
                new != SUBMODULE and path not in allowed):
            return (f"Refusing to publish a change to {path}: it is not the "
                    "manifest, a file it includes, its AppStream file or a "
                    "submodule pin.")
    return None


if __name__ == "__main__":
    error = problem(*sys.argv[1:4])
    if error:
        print(f"::error::{error}")
        sys.exit(1)
