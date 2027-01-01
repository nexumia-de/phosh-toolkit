"""scripts/check-consumers.sh with small stand-in apps and toolkits in
local repositories: no network, no real app."""

import os
import shutil
import signal
import subprocess
import time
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
        for name in ("check-consumers.sh", "consumer-pins.sh", "consumer_names.py"):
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

    def command(self, *args):
        return [str(self.checkout / "scripts/check-consumers.sh"), "--work", str(self.work), *args]

    def env(self, **more):
        return {
            "PATH": "/usr/bin:/bin",
            "HOME": str(self.released.parent),
            "CHECK_CONSUMERS_BASE": str(self.base),
            **more,
        }

    def run(self, *args, **env):
        return subprocess.run(self.command(*args), capture_output=True, text=True, env=self.env(**env))

    @property
    def folder(self):
        """The folder the one run made for itself."""
        (folder,) = self.work.glob("check-consumers.*")
        return folder

    def log(self, name):
        return (self.folder / f"{name}.log").read_text()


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
    assert [path.name for path in world.folder.iterdir()] == ["pinned.log"]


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
    log = world.folder / "pinned.log"
    assert result.stdout.splitlines() == [
        f"consumer example/pinned: failed ({log})",
        f"consumer example/sub: failed ({world.folder / 'sub.log'})",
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
    assert (world.folder / "pinned/.phosh-toolkit/marker").read_text() == "good"
    assert (world.folder / "pinned.pinned/scripts/check.sh").exists()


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
    assert "url: https://example.org/other" in (world.folder / "pinned/de.nexumia.Test.yml").read_text()


def test_an_app_name_is_not_a_pattern(world):
    assert world.run("pinne.").returncode == 2
    assert world.run("example/.*").returncode == 2


def test_only_a_folder_of_its_own_is_used_and_emptied(world):
    """--work names the parent: what is there already stays."""
    world.pinned()
    for name in ("toolkit", "pinned", "pinned.pinned"):
        write(world.work / name / "mine", "keep")
    write(world.checkout / "marker", "good")
    result = world.run("pinned")
    assert result.stdout == "consumer example/pinned: passed\n", world.log("pinned")
    assert sorted(path.name for path in world.work.iterdir()) == [
        world.folder.name, "pinned", "pinned.pinned", "toolkit"
    ]
    assert all((world.work / name / "mine").read_text() == "keep" for name in ("toolkit", "pinned"))


def test_a_work_folder_with_characters_sed_reads(world):
    world.work = world.work.parent / "a&b|c d"
    world.pinned()
    write(world.checkout / "marker", "good")
    result = world.run("pinned")
    assert result.stdout == "consumer example/pinned: passed\n", world.log("pinned")


def test_a_missing_name_fails_even_when_the_check_cannot_run(world):
    """Taberna without Docker: its check fails with either toolkit."""
    world.pinned(check=MANIFEST_CHECK + "exit 1\n")
    write(world.checkout / "marker", "good")
    world.toolkit(world.checkout, names="def other(): pass\n")
    result = world.run("pinned")
    assert result.returncode == 1
    assert result.stdout.startswith("consumer example/pinned: failed (")


def test_a_check_that_cannot_run_and_loses_no_name_is_skipped(world):
    world.pinned(check=MANIFEST_CHECK + "exit 1\n")
    write(world.checkout / "marker", "good")
    result = world.run("pinned")
    assert result.returncode == 0
    assert "skipped: fails with the toolkit it pins too" in result.stdout


def test_a_check_that_fails_at_the_base_too_gives_no_verdict(world):
    """A yes or no cannot say whether the change broke more of the app."""
    world.pinned()
    write(world.checkout / "new", "the change")
    result = world.run("--base", "HEAD", "pinned")
    assert result.returncode == 0
    assert result.stdout.startswith(
        "consumer example/pinned: skipped: fails at the base HEAD too: no verdict on this change ("
    )
    assert "== with the toolkit at HEAD: scripts/check.sh" in world.log("pinned")


def test_a_break_of_the_change_itself_fails_with_a_base(world):
    world.pinned()
    write(world.checkout / "marker", "good")
    commit(world.checkout)
    write(world.checkout / "marker", "bad")
    result = world.run("--base", "HEAD", "pinned")
    assert result.returncode == 1
    assert result.stdout.startswith("consumer example/pinned: failed (")


def test_a_name_lost_before_the_change_is_skipped_and_one_lost_by_it_fails(world):
    world.pinned(check=MANIFEST_CHECK + "exit 1\n")
    write(world.checkout / "marker", "good")
    commit(world.checkout)
    world.toolkit(world.checkout, names="def other(): pass\n")
    assert world.run("--base", "HEAD", "pinned").returncode == 1
    commit(world.checkout)
    result = world.run("--base", "HEAD", "pinned")
    assert result.returncode == 0
    assert "skipped: fails with the toolkit it pins too" in result.stdout


def test_one_more_lost_name_than_at_the_base_fails(world):
    """The base lacks one name the app uses, the change removes a second."""
    uses = "from phosh_toolkit.thing import thing, second\n"
    world.pinned(uses=uses)
    world.toolkit(world.released, names="def thing(): pass\ndef second(): pass\n")
    newer = commit(world.released)
    app = world.base / "example/pinned"
    manifest = (app / "de.nexumia.Test.yml").read_text().replace(world.pin, newer)
    write(app / "de.nexumia.Test.yml", manifest)
    commit(app)
    world.toolkit(world.checkout, marker="good", names="def second(): pass\n")
    commit(world.checkout)
    # Only what the base lacks: the check fails (names), nothing is new.
    result = world.run("--base", "HEAD", "pinned")
    assert result.returncode == 0, result.stdout
    assert "skipped: the names it misses here" in result.stdout
    world.toolkit(world.checkout, marker="good", names="def other(): pass\n")
    result = world.run("--base", "HEAD", "pinned")
    assert result.returncode == 1
    log = max(world.work.glob("check-consumers.*/pinned.log"), key=lambda path: path.stat().st_mtime)
    only = log.read_text().split("== only this checkout lacks:\n")[1]
    assert only == "names: app.py:1: phosh_toolkit.thing has no second\n"


def test_a_base_that_is_no_commit_is_a_wrong_call(world):
    result = world.run("--base", "nothing", "pinned")
    assert result.returncode == 2
    assert '--base "nothing" is no commit' in result.stderr
    assert not world.work.exists()
    assert world.run("--base", "", "pinned").returncode == 2


def test_a_check_that_takes_too_long_is_stopped(world):
    world.pinned(check=MANIFEST_CHECK + "sleep 60\n")
    write(world.checkout / "marker", "good")
    started = time.monotonic()
    result = world.run("pinned", CHECK_CONSUMERS_TIMEOUT="1")
    assert time.monotonic() - started < 30
    assert "skipped: fails with the toolkit it pins too" in result.stdout
    assert world.log("pinned").count("check-consumers: stopped after 1 s") == 2


def test_in_a_github_job_a_skipped_app_is_a_warning(world):
    world.pinned(check="")
    result = world.run("pinned", GITHUB_ACTIONS="true")
    assert result.stdout.splitlines() == [
        "::warning title=consumer example/pinned::skipped: no scripts/check.sh",
        "consumer example/pinned: skipped: no scripts/check.sh",
    ]


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.mark.parametrize("sign, status", [(signal.SIGTERM, 143), (signal.SIGINT, 130)])
def test_a_signal_stops_the_check_and_leaves_no_clone_and_no_verdict(world, sign, status):
    """The app's check and what it started end with the script."""
    pid_file = world.work.parent / "pid"
    world.pinned(check=MANIFEST_CHECK + f'sleep 300 &\necho $! > "{pid_file}"\nwait\n')
    write(world.checkout / "marker", "good")
    # pytest may have been started with SIGINT ignored ("check.sh &").
    process = subprocess.Popen(
        world.command("pinned"),
        stdout=subprocess.PIPE,
        text=True,
        env=world.env(),
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),
    )
    for _ in range(200):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        time.sleep(0.05)
    sleeper = int(pid_file.read_text())
    assert alive(sleeper)
    process.send_signal(sign)
    output, _ = process.communicate(timeout=20)
    assert process.returncode == status
    assert output == ""
    for _ in range(100):
        if not alive(sleeper):
            break
        time.sleep(0.05)
    assert not alive(sleeper)
    assert [path.name for path in world.folder.iterdir()] == ["pinned.log"]


def test_a_snapshot_that_fails_ends_the_run_without_a_verdict(world):
    world.pinned()
    write(world.checkout / "marker", "good")
    tools = world.work.parent / "tools"
    write(tools / "tar", "#!/bin/sh\nexit 1\n", 0o755)
    result = world.run("pinned", PATH=f"{tools}:/usr/bin:/bin")
    assert result.returncode == 3
    assert result.stdout == ""
    assert "no verdict" in result.stderr
    assert list(world.work.iterdir()) == []


def test_a_work_folder_with_a_backslash(world):
    world.work = world.work.parent / "a\\b"
    world.pinned()
    world.sub()
    write(world.checkout / "marker", "good")
    result = world.run("pinned", "sub")
    assert result.stdout.splitlines() == [
        "consumer example/pinned: passed",
        "consumer example/sub: passed",
    ], world.log("pinned")


def test_the_check_runs_in_a_session_without_a_terminal(world):
    """sudo in an app's check cannot wait for a password."""
    sid = world.work.parent / "sid"
    world.pinned(check=MANIFEST_CHECK + f'ps -o sid= -p $$ > "{sid}"\n[ ! -t 0 ]\n')
    write(world.checkout / "marker", "good")
    result = world.run("pinned")
    assert result.stdout == "consumer example/pinned: passed\n", world.log("pinned")
    assert int(sid.read_text()) != os.getsid(0)


def test_a_clone_that_hangs_is_stopped_by_a_signal(world):
    pid_file = world.work.parent / "pid"
    tools = world.work.parent / "tools"
    write(
        tools / "git",
        f'#!/bin/sh\ncase "$*" in *"clone -q --depth 1"*) echo $$ > "{pid_file}"; exec sleep 300 ;; esac\n'
        'exec /usr/bin/git "$@"\n',
        0o755,
    )
    world.pinned()
    process = subprocess.Popen(
        world.command("pinned"),
        stdout=subprocess.PIPE,
        text=True,
        env=world.env(PATH=f"{tools}:/usr/bin:/bin"),
    )
    for _ in range(200):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        time.sleep(0.05)
    sleeper = int(pid_file.read_text())
    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=20)
    assert process.returncode == 143 and output == ""
    for _ in range(100):
        if not alive(sleeper):
            break
        time.sleep(0.05)
    assert not alive(sleeper)


def test_a_submodule_app_whose_pinned_check_fetched_its_toolkit_is_judged_at_the_base(world):
    """The pinned check initialises the submodule from the real address;
    the clone for the base must not be the one it ran in."""
    world.sub()
    write(world.checkout / "marker", "good")
    commit(world.checkout)
    write(world.checkout / "marker", "bad")
    result = world.run("--base", "HEAD", "sub")
    log = world.log("sub")
    assert result.stdout.startswith("consumer example/sub: failed ("), log
    assert result.returncode == 1
    assert "not our ref" not in log and "== with the toolkit at HEAD: scripts/check.sh test" in log


def test_two_names_of_a_module_the_base_lacks_too_are_no_failure(world):
    """One finding, not two lines of which one is left over."""
    world.pinned(uses="from phosh_toolkit.more import one, two\n")
    write(world.released / "lib/phosh_toolkit/more.py", "one = two = 1\n")
    newer = commit(world.released)
    app = world.base / "example/pinned"
    write(app / "de.nexumia.Test.yml", (app / "de.nexumia.Test.yml").read_text().replace(world.pin, newer))
    commit(app)
    write(world.checkout / "marker", "good")
    commit(world.checkout)
    result = world.run("--base", "HEAD", "pinned")
    assert result.returncode == 0, world.log("pinned")
    assert "skipped: the names it misses here" in result.stdout


def test_names_are_not_compared_when_the_pinned_toolkit_was_not_fetched(world):
    world.pinned(check="#!/bin/sh\nexit 1\n")
    world.toolkit(world.checkout, names="def other(): pass\n")
    result = world.run("pinned")
    assert result.returncode == 0
    assert result.stdout.startswith(
        "consumer example/pinned: skipped: fails with the toolkit it pins too; "
        "names not compared: the pinned toolkit was not fetched ("
    )


def failing(world, tool, *parts, status=1):
    """A PATH on which TOOL fails when its arguments have all of PARTS."""
    tools = world.work.parent / "tools"
    tests = " && ".join(f'case "$*" in *"{part}"*) true ;; *) false ;; esac' for part in parts)
    write(tools / tool, f'#!/bin/sh\nif {tests}; then exit {status}; fi\nexec /usr/bin/{tool} "$@"\n', 0o755)
    return f"{tools}:/usr/bin:/bin"


@pytest.mark.parametrize(
    "app, tool, parts",
    [
        ("pinned", "cp", ("/pinned.pinned",)),
        ("pinned", "cp", ("/pinned.base",)),
        ("pinned", "sed", ("-i", "/pinned/de.nexumia.Test.yml")),
        ("pinned", "sed", ("-i", "/pinned.base/de.nexumia.Test.yml")),
        ("sub", "git", ("/sub -c", "submodule --quiet update")),
        ("sub", "git", ("/sub.base -c", "submodule --quiet update")),
        ("sub", "git", ("/sub.base", "update-index")),
    ],
)
def test_a_preparation_that_fails_ends_the_run_without_a_verdict(world, app, tool, parts):
    getattr(world, app)()
    write(world.checkout / "marker", "good")
    commit(world.checkout)
    write(world.checkout / "marker", "bad")
    result = world.run("--base", "HEAD", app, PATH=failing(world, tool, *parts))
    assert result.returncode == 3, result.stdout
    assert result.stdout == ""
    source = "check-consumers.sh:" if tool == "cp" else "consumer-pins.sh:"
    assert "no verdict" in result.stderr and source in result.stderr


@pytest.mark.parametrize("missing", ["setsid", "timeout", "python3"])
def test_without_a_tool_it_needs_there_is_no_verdict(world, missing):
    tools = world.work.parent / "tools"
    tools.mkdir()
    for name in {"bash", "dirname", "git", "sed", "setsid", "timeout", "python3"} - {missing}:
        (tools / name).symlink_to(f"/usr/bin/{name}")
    result = world.run("pinned", PATH=str(tools))
    assert result.returncode == 3
    assert f"{missing} is missing" in result.stderr


def test_a_process_the_check_leaves_behind_does_not_hold_the_caller(world):
    """It must not inherit the descriptor the script keeps for its errors."""
    pid_file = world.work.parent / "pid"
    world.pinned(check=MANIFEST_CHECK + f'setsid sleep 30 &\necho $! > "{pid_file}"\n')
    write(world.checkout / "marker", "good")
    started = time.monotonic()
    result = world.run("pinned")  # reads stdout and stderr to their end
    assert time.monotonic() - started < 15
    assert result.stdout == "consumer example/pinned: passed\n"
    os.kill(int(pid_file.read_text()), signal.SIGKILL)


def test_a_name_check_that_crashes_is_no_empty_list(world):
    world.pinned()
    write(world.checkout / "marker", "good")
    write(world.checkout / "scripts/consumer_names.py", "raise SystemExit('broken')\n")
    result = world.run("pinned")
    assert result.returncode == 3 and result.stdout == ""
    assert f"see {world.folder / 'pinned.log'}; no verdict" in result.stderr
    assert "broken" in world.log("pinned")


def test_an_error_of_git_is_not_no_match(world):
    world.pinned()
    write(world.checkout / "marker", "good")
    result = world.run("pinned", PATH=failing(world, "git", "grep -qF", status=2))
    assert result.returncode == 3 and result.stdout == ""
    assert "consumer-pins.sh:" in result.stderr


def test_clones_that_cannot_be_removed_do_not_end_the_run(world):
    world.pinned()
    world.sub()
    write(world.checkout / "marker", "good")
    result = world.run("pinned", "sub", PATH=failing(world, "find", "-name pinned.pinned"))
    assert result.stdout.splitlines() == [
        "consumer example/pinned: passed",
        "consumer example/sub: passed",
    ]
    assert result.returncode == 0
    assert "could not remove all clones of pinned" in result.stderr
