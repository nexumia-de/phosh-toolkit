#!/usr/bin/env python3
"""Release automation for app repositories (docs/releases.md).

Reads `release.toml` in the app repository root:

    metainfo = "data/de.nexumia.MyApp.metainfo.xml"
    version-files = ["meson.build", "myapp/__init__.py"]
    fragments = "changelog.d"          # default
    tag-prefix = "v"                   # default; the tag is <prefix><version>

    [screenshots]                      # optional
    env = { MYAPP_DEMO = "{root}/tests/data/demo" }
    expose = ["{root}/tests/data/demo"]
    delay = 3

    [[screenshots.shot]]
    name = "main"
    caption = "The main window"
    actions = ["win.show-thing"]

Commands:

    release.py check [--changed FILE]      validate changelog fragments; with
                                           the files a pull request changed,
                                           also require one
    release.py next-version                version the pending fragments ask for
    release.py prepare [--version V] [--repo OWNER/REPO]
                                           bump the version, add the metainfo
                                           <release>, list the screenshots of
                                           the release, delete the fragments
    release.py notes VERSION               release notes as Markdown
    release.py latest [--metainfo FILE]    newest stable release version
    release.py tag VERSION                 the release's tag, <tag-prefix><version>
    release.py devel --suffix S            add a development <release> with the
                                           pending fragments (nightly builds)
    release.py screenshots --out DIR [--quick] [--check-metainfo FILE] -- COMMAND...
                                           take every screenshot of every shot;
                                           --quick: each shot once (phone, light)
    release.py flathub-manifest MANIFEST_JSON --url URL --tag TAG --commit SHA
                                           the manifest for a Flathub submission
                                           (needs no release.toml; exit code 3
                                           if the app module has no
                                           `type: dir` source)

Standard library only (Python 3.11+), so CI runs it without installing
anything. This file holds the commands; their parts are next to it:
release_config.py (release.toml), release_fragments.py,
release_metainfo.py, release_screenshots.py and flathub_manifest.py.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from flathub_manifest import flathub_manifest
from release_config import Config, NotApplicable, ReleaseError
from release_fragments import (MAX_ENTRY, TYPES, fragments, needs_fragment,
                               too_long)
from release_metainfo import (bumped_version_file, current_version,
                              insert_release, latest_release, next_version,
                              notes, parse_version, replace_screenshots)
from release_screenshots import check_listed, take_screenshots


def cmd_check(config, args):
    found = fragments(config)
    checked = found
    if args.changed:
        changed = [line.strip() for line in
                   Path(args.changed).read_text().splitlines() if line.strip()]
        added = {str(p.relative_to(config.root)) for p, _, _ in found}
        rel = str(config.fragments.relative_to(config.root))
        if needs_fragment(changed, rel) and not added & set(changed):
            raise ReleaseError(
                f"add a changelog fragment {rel}/<slug>.<{'|'.join(TYPES)}>.md "
                "with one sentence for users, or the label no-changelog if "
                "nothing changes for them (docs/releases.md in phosh-toolkit)")
        checked = [f for f in found
                   if str(f[0].relative_to(config.root)) in changed]
    long = too_long(config, checked)
    if long:
        message = (f"changelog entries are one sentence of at most {MAX_ENTRY} "
                   "characters (docs/releases.md in phosh-toolkit):\n  "
                   + "\n  ".join(long))
        # Only a pull request's own fragments fail: those merged before
        # the limit must not turn every other pull request red.
        if args.changed:
            raise ReleaseError(message)
        print(f"warning: {message}", file=sys.stderr)
    for path, kind, entries in found:
        print(f"{path.name} ({kind}): {' | '.join(entries)}")


def cmd_next_version(config, args):
    found = fragments(config)
    if not found:
        raise ReleaseError("no changelog fragments")
    text = config.metainfo.read_text(encoding="utf-8")
    print(next_version(current_version(text), found))


def cmd_prepare(config, args):
    found = fragments(config)
    if not found:
        print("No changelog fragments: nothing to release.", file=sys.stderr)
        return 3
    text = config.metainfo.read_text(encoding="utf-8")
    current = current_version(text)
    version = args.version or next_version(current, found)
    if parse_version(version) <= parse_version(current):
        raise ReleaseError(f"version {version} is not newer than {current}")
    # Everything that can fail comes before the first write: a half-bumped
    # app would make the next run fail on its version files.
    bumped = [(path, bumped_version_file(path, current, version))
              for path in config.version_files]
    entries = [e for _, _, es in found for e in es]
    text = insert_release(text, version, args.date, entries)
    if config.shots:
        if not args.repo:
            raise ReleaseError("--repo is needed for the screenshot URLs")
        base = f"https://github.com/{args.repo}/releases/download/{config.tag_prefix}{version}/"
        text = replace_screenshots(text, config.shots, base)
    try:
        ET.fromstring(text)
    except ET.ParseError as error:
        raise ReleaseError(f"the metainfo would not be valid XML: {error}") from error
    for path, content in bumped:
        path.write_text(content, encoding="utf-8")
    config.metainfo.write_text(text, encoding="utf-8")
    for path, _, _ in found:
        path.unlink()
    print(version)
    return 0


def cmd_notes(config, args):
    print(notes(config.metainfo.read_text(encoding="utf-8"), args.version), end="")


def cmd_latest(config, args):
    path = Path(args.metainfo) if args.metainfo else config.metainfo
    # An empty line for an app without a stable release.
    print(latest_release(path.read_text(encoding="utf-8")) or "")


def cmd_tag(config, args):
    print(config.tag_prefix + args.version)


def cmd_devel(config, args):
    text = config.metainfo.read_text(encoding="utf-8")
    found = fragments(config)
    current = current_version(text)
    upcoming = next_version(current, found) if found else current
    version = f"{upcoming}~dev.{args.suffix}"
    text = insert_release(text, version, args.date,
                          [e for _, _, es in found for e in es], kind="development")
    ET.fromstring(text)
    config.metainfo.write_text(text, encoding="utf-8")
    print(version)


def cmd_screenshots(config, args):
    if not config.shots:
        print("release.toml lists no screenshots.", file=sys.stderr)
        return 0
    out = Path(args.out)
    if args.quick and args.check_metainfo:
        raise ReleaseError("--check-metainfo needs every screenshot: leave out --quick")
    take_screenshots(config, out, args.command, quick=args.quick)
    if args.check_metainfo:
        check_listed(Path(args.check_metainfo).read_text(encoding="utf-8"), out)
    return 0


def cmd_flathub_manifest(config, args):
    with open(args.manifest, encoding="utf-8") as f:
        manifest = json.load(f)
    if not re.fullmatch(r"[0-9a-f]{40}", args.commit):
        raise ReleaseError(f"--commit must be a full SHA, not {args.commit!r}")
    result = flathub_manifest(manifest, args.url, args.tag, args.commit)
    print(json.dumps(result, indent=2, ensure_ascii=False))


# Commands that work without a release.toml.
NO_CONFIG = {"flathub-manifest"}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=".",
                        help="app repository root (default: .)")
    sub = parser.add_subparsers(dest="command_name", required=True)
    p = sub.add_parser("check")
    p.add_argument("--changed", help="file with the changed paths, one per line")
    p.set_defaults(func=cmd_check)
    sub.add_parser("next-version").set_defaults(func=cmd_next_version)
    today = datetime.date.today().isoformat()
    p = sub.add_parser("prepare")
    p.add_argument("--version")
    p.add_argument("--date", default=today)
    p.add_argument("--repo", help="OWNER/REPO for the screenshot URLs")
    p.set_defaults(func=cmd_prepare)
    p = sub.add_parser("notes")
    p.add_argument("version")
    p.set_defaults(func=cmd_notes)
    p = sub.add_parser("latest")
    p.add_argument("--metainfo", help="read this file instead")
    p.set_defaults(func=cmd_latest)
    p = sub.add_parser("tag")
    p.add_argument("version")
    p.set_defaults(func=cmd_tag)
    p = sub.add_parser("devel")
    p.add_argument("--suffix", required=True)
    p.add_argument("--date", default=today)
    p.set_defaults(func=cmd_devel)
    p = sub.add_parser("screenshots")
    p.add_argument("--out", required=True)
    p.add_argument("--quick", action="store_true",
                   help="each shot once, at the first size and colour scheme")
    p.add_argument("--check-metainfo")
    p.add_argument("command", nargs="+")
    p.set_defaults(func=cmd_screenshots)
    p = sub.add_parser("flathub-manifest")
    p.add_argument("manifest", help="JSON from flatpak-builder --show-manifest")
    p.add_argument("--url", required=True, help="git URL of the app repository")
    p.add_argument("--tag", required=True)
    p.add_argument("--commit", required=True)
    p.set_defaults(func=cmd_flathub_manifest)
    args = parser.parse_args(argv)
    try:
        config = None if args.command_name in NO_CONFIG else Config(args.root)
        return args.func(config, args) or 0
    except NotApplicable as error:
        print(f"not applicable: {error}", file=sys.stderr)
        return 3
    except (ReleaseError, subprocess.CalledProcessError) as error:
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print("::error::" + str(error).replace("\n", "%0A"), file=sys.stderr)
        else:
            print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
