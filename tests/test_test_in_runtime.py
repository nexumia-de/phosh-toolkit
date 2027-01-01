"""scripts/test-in-runtime.sh and the job that runs it, with stand-ins for
flatpak, pip, the buses and the display. That real suites pass in the real
runtime is in docs/runtime-tests.md."""

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "test-in-runtime.sh"
APP = "de.nexumia.MyApp"

# "flatpak info" knows one app; "flatpak run" prints what it was given and
# ends like the tests would. With TESTS_HANG it runs until it is killed, next
# to a helper in a session of its own, as GTK's image loaders are; both
# ignore SIGTERM with TESTS_HANG=hard.
FLATPAK = f"""
if [ "$1" = info ]; then [ "$2" = {APP} ]; exit; fi
echo "home $HOME"
echo "installation $FLATPAK_USER_DIR"
echo "system bus $DBUS_SYSTEM_BUS_ADDRESS"
echo "data ${{XDG_DATA_HOME-unset}}"
printf 'argument %s\\n' "$@"
if [ -n "$TESTS_HANG" ]; then
  [ "$TESTS_HANG" = hard ] && trap '' TERM
  setsid sleep 61 &
  echo "running $$ $!"
  sleep 62
fi
exit "$TESTS_END"
"""

# The venv's pip, which notes that it ran and can be told to fail or hang.
PIP = """#!/bin/sh
echo pip >> "$PIP_LOG"
[ -z "$PIP_HANG" ] || { echo "running $$"; exec sleep 63; }
[ -z "$PIP_FAILS" ] || exit 1
while [ "$1" != --target ]; do shift; done
touch "$2/pytest.py"
"""


def command(path, text):
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


@pytest.fixture
def start(tmp_path):
    """Starts the script; "run" below also waits for it."""
    for name in ("bin", "home", "tmp", "app"):
        (tmp_path / name).mkdir()
    bin_ = tmp_path / "bin"
    command(bin_ / "flatpak", FLATPAK)
    # All packages are there.
    command(bin_ / "dpkg-query", 'printf "install ok installed"')
    (tmp_path / "pip").write_text(PIP)
    command(bin_ / "python3", f'mkdir -p "$3/bin"; cp "{tmp_path}/pip" "$3/bin/pip"; chmod +x "$3/bin/pip"')
    command(bin_ / "dbus-run-session", '[ "$1" = -- ] && shift; exec "$@"')
    command(bin_ / "xvfb-run", '[ "$1" = -a ] && shift; exec "$@"')
    command(bin_ / "dbus-daemon", 'echo unix:path=/stand-in; exec sleep 60')

    def start(*args, end=0, **env):
        environment = {
            **os.environ,
            "PATH": f"{bin_}:{os.environ['PATH']}",
            "HOME": str(tmp_path / "home"),
            "TMPDIR": str(tmp_path / "tmp"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "PIP_LOG": str(tmp_path / "pip.log"),
            "TESTS_END": str(end),
            **env,
        }
        environment.pop("FLATPAK_USER_DIR", None)
        return subprocess.Popen(["bash", str(SCRIPT), *args], cwd=tmp_path / "app",
                                env=environment, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    return start


@pytest.fixture
def run(start):
    def run(*args, **options):
        process = start(*args, **options)
        out, err = process.communicate(timeout=30)
        return subprocess.CompletedProcess(process.args, process.returncode, out, err)

    return run


def alive(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()[0] != "Z"
    except FileNotFoundError:
        return False


def stop(process, number):
    """Signals the script once "running PID..." is printed: those PIDs."""
    for line in process.stdout:
        if line.startswith("running "):
            break
    pids = line.split()[1:]
    assert all(alive(pid) for pid in pids)
    process.send_signal(number)
    # Ends when nothing holds the output open any more, too.
    process.communicate(timeout=30)
    return pids


def seen(result, key):
    return [line.removeprefix(f"{key} ") for line in result.stdout.splitlines()
            if line.startswith(f"{key} ")]


def test_the_checkout_is_tested_with_the_given_arguments(run, tmp_path):
    result = run(APP, "-k", "two words")
    assert result.returncode == 0, result.stderr
    arguments = seen(result, "argument")
    assert arguments[0] == "run"
    assert f"--cwd={tmp_path}/app" in arguments
    assert f"--filesystem={tmp_path}/app:ro" in arguments
    # Only what the app itself may do.
    assert not [a for a in arguments if a.startswith("--share")]
    # Apps take the stand-in servers from there.
    assert f"--env=PHOSH_TOOLKIT_TESTS={ROOT}/tests/lib" in arguments
    assert f"--filesystem={ROOT}/tests/lib:ro" in arguments
    after = arguments[arguments.index(APP) + 1:]
    assert after[:2] == ["-m", "pytest"]
    # GTK's icon cache crashes some runs without it.
    assert ("-p", "keep_icons") in zip(after, after[1:])
    assert after[-2:] == ["-k", "two words"]


def test_the_users_app_data_is_out_of_reach(run, tmp_path):
    """flatpak keeps it in $HOME/.var/app, the apps in $XDG_DATA_HOME/flatpak."""
    result = run(APP)
    assert result.returncode == 0, result.stderr
    home, = seen(result, "home")
    assert Path(home).is_relative_to(tmp_path / "tmp")
    assert seen(result, "data") == ["unset"]
    assert seen(result, "installation") == [f"{tmp_path}/data/flatpak"]


@pytest.mark.parametrize("end", [0, 1, 2])
def test_the_status_is_pytests_and_nothing_is_left(run, tmp_path, end):
    result = run(APP, end=end)
    assert result.returncode == end, result.stderr
    assert list((tmp_path / "tmp").iterdir()) == []


@pytest.mark.parametrize("hang", ["yes", "hard"])
@pytest.mark.parametrize("number", [signal.SIGHUP, signal.SIGINT, signal.SIGTERM])
def test_a_stopped_run_leaves_nothing_behind(start, tmp_path, number, hang):
    """Without the traps the tests ran on, without a work folder."""
    process = start(APP, TESTS_HANG=hang)
    begin = time.monotonic()
    pids = stop(process, number)
    assert time.monotonic() - begin < 20
    assert process.returncode == 128 + number
    assert len(pids) == 2
    assert not [pid for pid in pids if alive(pid)]
    assert list((tmp_path / "tmp").iterdir()) == []


def test_a_run_stopped_while_pip_works_leaves_nothing_behind(start, tmp_path):
    process = start(APP, PIP_HANG="yes")
    pid, = stop(process, signal.SIGTERM)
    assert process.returncode == 143
    assert not alive(pid)
    assert list((tmp_path / "tmp").iterdir()) == []
    assert list((tmp_path / "cache/phosh-toolkit/runtime-test").iterdir()) == []


def test_pytest_is_downloaded_once(run, tmp_path):
    for _ in range(2):
        result = run(APP)
        assert result.returncode == 0, result.stderr
    assert (tmp_path / "pip.log").read_text() == "pip\n"
    folder, = (tmp_path / "cache/phosh-toolkit/runtime-test").iterdir()
    assert (folder / "pytest.py").is_file()
    assert f"--filesystem={folder}:ro" in seen(result, "argument")


def test_a_failed_download_is_not_kept(run, tmp_path):
    assert run(APP, PIP_FAILS="yes").returncode == 1
    assert list((tmp_path / "cache/phosh-toolkit/runtime-test").iterdir()) == []
    assert run(APP).returncode == 0


def test_the_hosts_system_bus_is_out_of_reach(run):
    result = run(APP, DBUS_SYSTEM_BUS_ADDRESS="unix:path=/host")
    assert result.returncode == 0, result.stderr
    assert seen(result, "system bus") == ["unix:path=/stand-in"]


def test_an_app_that_is_not_installed_stops(run):
    result = run("de.nexumia.Other")
    assert result.returncode == 2
    assert "de.nexumia.Other is not installed" in result.stderr


@pytest.mark.parametrize("args", [(), ("-v",)])
def test_without_an_app_it_stops(run, args):
    result = run(*args)
    assert result.returncode == 2
    assert "usage" in result.stderr


# --toolkit


@pytest.fixture
def toolkit(tmp_path):
    package = tmp_path / "toolkit/lib/phosh_toolkit"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    return tmp_path / "toolkit"


def test_a_toolkit_checkout_replaces_the_apps(run, toolkit):
    result = run("--toolkit", "../toolkit", APP, "-v")
    assert result.returncode == 0, result.stderr
    arguments = seen(result, "argument")
    assert f"--filesystem={toolkit}/lib:ro" in arguments
    assert f"--env=RUNTIME_TEST_TOOLKIT={toolkit}/lib/phosh_toolkit" in arguments
    assert f"--env=PHOSH_TOOLKIT_TESTS={toolkit}/tests/lib" in arguments
    path, = (a for a in arguments if a.startswith("--env=PYTHONPATH="))
    assert path.startswith(f"--env=PYTHONPATH={toolkit}/lib:")
    assert arguments[-1] == "-v"


@pytest.mark.parametrize("args", [("--toolkit",), ("--toolkit", "nowhere", APP)])
def test_a_wrong_toolkit_stops(run, args):
    assert run(*args).returncode == 2


@pytest.fixture
def suite(tmp_path, toolkit):
    """Runs pytest with the plugin on an app whose "pythonpath" names a
    toolkit of its own, as Cirro's does."""
    package = tmp_path / "app/toolkit/lib/phosh_toolkit"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    (tmp_path / "app/pytest.ini").write_text("[pytest]\npythonpath = toolkit/lib\n")

    def suite(test, wanted=None):
        # Without the toolkit: pytest 9 puts "pythonpath" before PYTHONPATH
        # ahead of the plugin, so the plugin must not count on it. The host's
        # pytest 7 has another order.
        (tmp_path / "app/test_app.py").write_text(test)
        environment = {**os.environ, "PYTHONPATH": f"{SCRIPT.parent}/runtime-test"}
        environment.pop("RUNTIME_TEST_TOOLKIT", None)
        if wanted:
            environment["RUNTIME_TEST_TOOLKIT"] = str(wanted)
        return subprocess.run(
            [sys.executable, "-m", "pytest", "-p", "phosh_toolkit_used", "-q"],
            cwd=tmp_path / "app", env=environment, capture_output=True, text=True, timeout=30)

    return suite


USES = "import phosh_toolkit\ndef test(): pass\n"


def test_the_run_names_the_apps_toolkit(suite, tmp_path):
    result = suite(USES)
    assert result.returncode == 0, result.stdout
    assert f"phosh_toolkit: {tmp_path}/app/toolkit/lib/phosh_toolkit\n" in result.stdout


def test_the_run_says_when_no_toolkit_was_used(suite):
    result = suite("def test(): pass\n")
    assert result.returncode == 0, result.stdout
    assert "phosh_toolkit: not imported\n" in result.stdout


def test_the_given_toolkit_wins_over_the_apps_pythonpath(suite, toolkit):
    wanted = toolkit / "lib/phosh_toolkit"
    result = suite(USES, wanted)
    assert result.returncode == 0, result.stdout
    assert f"phosh_toolkit: {wanted}\n" in result.stdout


def test_another_toolkit_than_the_given_one_fails(suite, toolkit):
    """A conftest.py that imports the package anew, say."""
    wanted = toolkit / "lib/phosh_toolkit"
    result = suite("import sys\ndel sys.modules['phosh_toolkit']\n" + USES, wanted)
    assert result.returncode == 1, result.stdout
    assert f"should have run with {wanted}" in result.stdout


# The workflow


def job(name):
    text = (ROOT / ".github/workflows/flatpak.yml").read_text()
    return re.search(rf"(?ms)^  {name}:\n.*?(?=^  \w[\w-]*:\n|\Z)", text)[0]


def test_flatpak_ok_waits_for_the_tests():
    """Without it a failing suite would not stop a merge."""
    assert re.search(r"needs: \[.*\bruntime-tests\b.*\]", job("ok"))


def test_only_report_lets_the_tests_fail():
    tests = job("runtime-tests")
    assert re.findall(r"continue-on-error: (.*)", tests) == [
        "${{ inputs.runtime-tests == 'report' }}"]


def test_the_selftest_requires_them_for_a_real_app():
    text = (ROOT / ".github/workflows/selftest.yml").read_text()
    assert re.search(r"app-repository: nexumia-de/pulsus\n(?:      .*\n)*      runtime-tests: require\n", text)
