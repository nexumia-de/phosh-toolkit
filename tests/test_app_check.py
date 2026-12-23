"""examples/check.sh, the check command an app copies, with a stand-in
for the toolkit's repository and for the commands that need a display."""

import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
TEMPLATE = ROOT / "examples" / "check.sh"
IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.org"]


def git(folder, *args):
    result = subprocess.run(
        ["git", "-C", str(folder), *IDENTITY, *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


def commit_toolkit(toolkit, version, precheck="exit 0"):
    script(toolkit / "scripts/apt-install.sh", "exit 0")
    script(toolkit / "scripts/precheck.sh", precheck)
    shutil.copy(ROOT / "scripts/test-session.sh", toolkit / "scripts")
    (toolkit / "version").write_text(version)
    git(toolkit, "add", ".")
    git(toolkit, "commit", "-q", "-m", version)
    return git(toolkit, "rev-parse", "HEAD")


def pin(app, url, commit):
    (app / "de.nexumia.Test.yml").write_text(
        "modules:\n  - name: phosh-toolkit\n    sources:\n      - type: git\n"
        f"        url: {url}\n        tag: v1\n        commit: {commit}\n"
        "  - name: test\n    sources:\n      - type: git\n        commit: other\n"
    )


@pytest.fixture
def world(tmp_path):
    """toolkit repository, app repository and a run function."""
    toolkit, app, bin_dir = tmp_path / "toolkit", tmp_path / "app", tmp_path / "bin"
    toolkit.mkdir()
    git(toolkit, "init", "-q")
    (app / "scripts").mkdir(parents=True)
    git(app, "init", "-q")
    git(app, "commit", "-q", "--allow-empty", "-m", "app")
    (app / "scripts/check.sh").write_text(TEMPLATE.read_text())
    script(bin_dir / "dbus-run-session", 'echo "PYTHONPATH=$PYTHONPATH $*"; echo "runtime=$XDG_RUNTIME_DIR"; exit "${TESTS_EXIT:-0}"')

    def run(*args, **env):
        return subprocess.run(
            ["bash", str(app / "scripts/check.sh"), *args],
            cwd=tmp_path,
            env={**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", **env},
            capture_output=True,
            text=True,
        )

    return toolkit, app, run


def test_tests_run_with_the_pinned_commit_not_the_newest(world):
    toolkit, app, run = world
    pinned = commit_toolkit(toolkit, "pinned")
    newest = commit_toolkit(toolkit, "newest")
    pin(app, toolkit, pinned)
    result = run("-k", "one")
    assert result.returncode == 0, result.stderr
    assert (app / ".phosh-toolkit/version").read_text() == "pinned"
    assert "PYTHONPATH=.phosh-toolkit/lib" in result.stdout
    assert "-m pytest -v -k one" in result.stdout
    # A new pin and a leftover change in the checkout.
    (app / ".phosh-toolkit/version").write_text("changed by hand")
    pin(app, toolkit, newest)
    assert run().returncode == 0
    assert (app / ".phosh-toolkit/version").read_text() == "newest"


def test_the_tests_do_not_get_the_real_runtime_directory(world, tmp_path):
    """The document portal of the tests' session bus would mount over the
    user's /run/user/<uid>/doc."""
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    result = run(XDG_RUNTIME_DIR=str(tmp_path))
    assert result.returncode == 0, result.stderr
    assert "runtime=/" in result.stdout
    assert f"runtime={tmp_path}\n" not in result.stdout


def test_a_change_by_hand_in_the_checkout_is_discarded(world):
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    assert run().returncode == 0
    (app / ".phosh-toolkit/version").write_text("changed by hand")
    assert run().returncode == 0
    assert (app / ".phosh-toolkit/version").read_text() == "pinned"


def test_a_second_run_does_not_need_the_lock(world):
    """Two runs side by side: the lock file stands in for the other one."""
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    assert run().returncode == 0
    (app / ".phosh-toolkit/.git/index.lock").touch()
    result = run()
    assert result.returncode == 0, result.stderr


def test_a_second_run_does_not_set_the_checkout_up_again(world):
    """The same for "git init", which locks the configuration."""
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    assert run().returncode == 0
    (app / ".phosh-toolkit/.git/config.lock").touch()
    result = run()
    assert result.returncode == 0, result.stderr


def test_first_runs_side_by_side_wait_for_each_other(world):
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    head = git(app, "rev-parse", "HEAD")
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: run(), range(6)))
    assert [r.stderr for r in results if r.returncode] == []
    assert git(app, "rev-parse", "HEAD") == head


def test_an_unfinished_checkout_does_not_reach_the_app_repository(world):
    """Git passes over a .git that is no repository yet, up to the app's."""
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    head = git(app, "rev-parse", "HEAD")
    (app / ".phosh-toolkit/.git").mkdir(parents=True)
    result = run()
    assert git(app, "rev-parse", "HEAD") == head
    assert result.returncode == 0, result.stderr
    assert (app / ".phosh-toolkit/version").read_text() == "pinned"


def test_the_app_repository_is_left_alone(world):
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    head = git(app, "rev-parse", "HEAD")
    assert run().returncode == 0
    assert git(app, "rev-parse", "HEAD") == head


def test_an_inherited_git_dir_does_not_redirect_the_fetch(world):
    """Git sets GIT_DIR for hooks in a linked worktree."""
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned"))
    head = git(app, "rev-parse", "HEAD")
    result = run(GIT_DIR=str(app / ".git"))
    assert git(app, "rev-parse", "HEAD") == head
    assert result.returncode == 0, result.stderr
    assert (app / ".phosh-toolkit/version").read_text() == "pinned"


def test_a_manifest_without_a_commit_stops(world):
    _, app, run = world
    pin(app, "unused", "v0.15.0")
    result = run()
    assert result.returncode == 1
    assert "no phosh-toolkit commit" in result.stderr


@pytest.mark.parametrize("precheck, tests_exit", [("exit 1", "0"), ("exit 0", "1")])
def test_a_failed_check_fails_the_command(world, precheck, tests_exit):
    toolkit, app, run = world
    pin(app, toolkit, commit_toolkit(toolkit, "pinned", precheck))
    result = run(TESTS_EXIT=tests_exit)
    assert result.returncode != 0
    assert "check: passed" not in result.stdout
