"""scripts/check-consumers.sh with small stand-in apps and toolkits in
local repositories: no network, no real app."""

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.org", "-c", "protocol.file.allow=always"]

TABLE = """# Used by

| App | Modules |
|---|---|
| [Pinned](https://github.com/example/pinned) (manifest) | `thing` |
| [Sub](https://github.com/example/sub) | `thing` |
| [Gone](https://github.com/example/gone) | `thing` |

`thing` is used by [nobody](https://github.com/example/not-an-app).

# Modules

| [Not](https://github.com/example/not-in-the-table) | x |
"""

# After examples/check.sh: the toolkit at the commit the manifest pins.
MANIFEST_CHECK = """#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
toolkit=.phosh-toolkit
pin() { sed -n "/- name: phosh-toolkit/,/commit:/s/^ *$1: *//p" de.nexumia.Test.yml; }
git init -q "$toolkit"
git -C "$toolkit" fetch -q --depth 1 "$(pin url)" "$(pin commit)"
git -C "$toolkit" checkout -q --force --detach "$(pin commit)"
echo "ran: $*"
grep -q good "$toolkit/marker"
"""

# After Cirro's check.sh: the toolkit is the submodule toolkit/.
SUBMODULE_CHECK = """#!/bin/bash
# Usage: scripts/check.sh [test [PYTEST-ARGUMENT...] | lint]
set -euo pipefail
cd "$(dirname "$0")/.."
[[ $(git submodule status toolkit) == " "* ]] ||
  git -c protocol.file.allow=always submodule update --init toolkit
echo "ran: $*"
[[ ${1:-} == test ]]
grep -q good toolkit/marker
"""


def git(folder, *args):
    result = subprocess.run(
        ["git", "-C", str(folder), *IDENTITY, *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def write(path, text, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(mode)


def init(folder):
    folder.mkdir(parents=True, exist_ok=True)
    git(folder, "init", "-q")


def commit(folder):
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", "state")
    return git(folder, "rev-parse", "HEAD")


class World:
    """A toolkit checkout with the script, a released toolkit and the apps."""

    def __init__(self, tmp_path):
        self.checkout = tmp_path / "checkout"
        self.released = tmp_path / "released"
        self.base = tmp_path / "base"
        self.work = tmp_path / "work"
        for name in ("check-consumers.sh", "consumer_names.py"):
            (self.checkout / "scripts").mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / "scripts" / name, self.checkout / "scripts")
        write(self.checkout / "docs/shared-connection.md", TABLE)
        self.toolkit(self.checkout, marker="bad")
        init(self.checkout)
        commit(self.checkout)
        init(self.released)
        self.toolkit(self.released)
        self.pin = commit(self.released)
        # Git's settings for the script and the apps' checks, which drop
        # those of the environment: local clones, and the toolkit that the
        # apps' .gitmodules name is the released one here.
        write(
            tmp_path / ".gitconfig",
            "[protocol \"file\"]\n\tallow = always\n"
            f"[url \"{self.released}\"]\n"
            "\tinsteadOf = https://github.com/nexumia-de/phosh-toolkit.git\n",
        )

    @staticmethod
    def toolkit(folder, marker="good", names="def thing(): pass\n"):
        write(folder / "marker", marker)
        write(folder / "lib/phosh_toolkit/thing.py", names)

    def app(self, name, check, uses="from phosh_toolkit.thing import thing\n"):
        app = self.base / "example" / name
        init(app)
        if check:
            write(app / "scripts/check.sh", check, 0o755)
        write(app / "app.py", uses)
        return app

    def pinned(self, check=MANIFEST_CHECK, **kwargs):
        app = self.app("pinned", check, **kwargs)
        write(
            app / "de.nexumia.Test.yml",
            "modules:\n  - name: phosh-toolkit\n    sources:\n      - type: git\n"
            f"        url: {self.released}\n        tag: v1\n        commit: {self.pin}\n"
            "  - name: test\n    sources:\n      - type: git\n"
            "        url: https://example.org/other\n        commit: other\n",
        )
        write(app / ".github/workflows/flatpak.yml", f"uses: example/toolkit/x.yml@{self.pin} # v1\n")
        commit(app)
        return app

    def sub(self, check=SUBMODULE_CHECK):
        app = self.app("sub", check)
        git(app, "submodule", "--quiet", "add", str(self.released), "toolkit")
        # As in the apps: the address in .gitmodules is the toolkit's.
        git(app, "config", "-f", ".gitmodules", "submodule.toolkit.url",
            "https://github.com/nexumia-de/phosh-toolkit.git")
        git(app, "config", "submodule.toolkit.url", str(self.released))
        commit(app)
        return app

    def run(self, *args):
        return subprocess.run(
            [str(self.checkout / "scripts/check-consumers.sh"), "--work", str(self.work), *args],
            capture_output=True,
            text=True,
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(self.work.parent),
                "CHECK_CONSUMERS_BASE": str(self.base),
            },
        )

    def log(self, name):
        return (self.work / f"{name}.log").read_text()


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_list_is_the_used_by_table(world):
    result = world.run("--list")
    assert result.stdout.split() == ["example/pinned", "example/sub", "example/gone"]


def test_the_real_table_lists_the_apps():
    result = subprocess.run(
        [str(ROOT / "scripts/check-consumers.sh"), "--list"], capture_output=True, text=True
    )
    apps = result.stdout.split()
    assert "nexumia-de/cirro" in apps and len(apps) == len(set(apps)) >= 11
    assert all(app.startswith("nexumia-de/") for app in apps)


def test_an_app_that_is_not_in_the_table_is_a_wrong_call(world):
    result = world.run("other")
    assert result.returncode == 2
    assert "not in the" in result.stderr


def test_a_manifest_pin_gets_the_checkout_with_its_uncommitted_changes(world):
    world.pinned()
    write(world.checkout / "marker", "good")  # not committed
    result = world.run("pinned")
    assert result.stdout == "consumer example/pinned: passed\n", world.log("pinned")
    assert result.returncode == 0
    assert "with the pinned toolkit" not in world.log("pinned")
    assert not (world.work / "pinned").exists()


def test_a_submodule_gets_the_checkout_and_only_the_tests_run(world):
    world.sub()
    write(world.checkout / "marker", "good")
    result = world.run("example/sub")
    assert result.stdout == "consumer example/sub: passed\n", world.log("sub")
    assert "ran: test" in world.log("sub")


def test_an_app_that_only_fails_with_the_checkout_fails(world):
    world.pinned()
    world.sub()
    result = world.run("pinned", "sub")
    log = world.work / "pinned.log"
    assert result.stdout.splitlines() == [
        f"consumer example/pinned: failed ({log})",
        f"consumer example/sub: failed ({world.work / 'sub.log'})",
    ]
    assert result.returncode == 1
    assert "== with the pinned toolkit" in log.read_text(), world.log("sub")


def test_a_name_the_checkout_lost_fails(world):
    world.pinned(uses="from phosh_toolkit.thing import thing\n")
    world.toolkit(world.checkout, names="def other(): pass\n")
    result = world.run("pinned")
    assert result.returncode == 1
    assert "app.py:1: phosh_toolkit.thing has no thing" in world.log("pinned")


def test_an_app_that_is_red_on_its_own_is_not_a_failure(world):
    world.pinned(check="#!/bin/sh\necho red; exit 1\n")
    write(world.checkout / "marker", "good")
    result = world.run("pinned")
    assert result.returncode == 0
    assert result.stdout.startswith("consumer example/pinned: skipped: fails with the toolkit it pins too (")


def test_what_cannot_be_checked_is_skipped_with_the_reason(world):
    world.pinned(check="")
    app = world.app("sub", SUBMODULE_CHECK)
    commit(app)
    result = world.run()
    assert result.returncode == 0
    lines = result.stdout.splitlines()
    assert lines[0] == "consumer example/pinned: skipped: no scripts/check.sh"
    assert lines[1].startswith("consumer example/sub: skipped: pins no phosh-toolkit")
    assert lines[2].startswith("consumer example/gone: skipped: clone of ")


def test_keep_leaves_the_clones(world):
    world.pinned()
    write(world.checkout / "marker", "good")
    world.run("--keep", "pinned")
    assert (world.work / "pinned/.phosh-toolkit/marker").read_text() == "good"
    assert (world.work / "pinned.pinned/scripts/check.sh").exists()


def test_an_ignored_file_is_not_part_of_the_snapshot(world):
    world.pinned(check=MANIFEST_CHECK + '[[ ! -e "$toolkit/secret" && -e "$toolkit/new" ]]\n')
    write(world.checkout / "marker", "good")
    write(world.checkout / ".gitignore", "secret\n")
    write(world.checkout / "secret", "x")
    write(world.checkout / "new", "x")
    result = world.run("pinned")
    assert result.stdout == "consumer example/pinned: passed\n", world.log("pinned")


def test_the_other_places_that_name_the_pinned_commit_follow(world):
    """Apps test that manifest and workflows pin one commit."""
    same = 'pins=$(grep -ho "[0-9a-f]\\{40\\}" de.nexumia.Test.yml .github/workflows/*.yml | sort -u)\n'
    world.pinned(check=MANIFEST_CHECK + same + '[[ $(wc -l <<<"$pins") -eq 1 ]]\n')
    write(world.checkout / "marker", "good")
    result = world.run("--keep", "pinned")
    assert result.stdout == "consumer example/pinned: passed\n", world.log("pinned")
    assert "url: https://example.org/other" in (world.work / "pinned/de.nexumia.Test.yml").read_text()
