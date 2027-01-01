"""scripts/test-in-runtime.sh with stand-ins for flatpak, pip, the bus
and the X server: what it asks flatpak to run."""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "test-in-runtime.sh"


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


@pytest.fixture
def world(tmp_path):
    bin_dir, app, toolkit = tmp_path / "bin", tmp_path / "app", tmp_path / "toolkit"
    app.mkdir()
    (toolkit / "lib/phosh_toolkit").mkdir(parents=True)
    (tmp_path / "ready/pytest").mkdir(parents=True)
    script(
        bin_dir / "flatpak",
        'if [ "$1" = info ]; then [ "$2" = de.nexumia.Test ]; exit; fi\n'
        'printf "%s\\n" "$@" > "$RECORD"; echo "bus=$DBUS_SESSION_BUS_ADDRESS"\n'
        'echo "$HOME" > "$RECORD.home"; echo "$FLATPAK_USER_DIR" > "$RECORD.installation"\n'
        'mkdir -p "$HOME/.var/app/de.nexumia.Test"; exit "${TESTS_EXIT:-0}"',
    )
    script(bin_dir / "dbus-run-session", 'shift; DBUS_SESSION_BUS_ADDRESS=test exec "$@"')
    script(bin_dir / "xvfb-run", 'shift; exec "$@"')
    # pip: what it was asked, and a pytest where it was told to put one.
    script(
        bin_dir / "python3",
        'echo "$*" >> "$PIP"\nwhile [ $# -gt 0 ]; do\n'
        '  if [ "$1" = --target ]; then mkdir -p "$2/pytest"; fi\n  shift\ndone',
    )
    script(bin_dir / "dbus-send", 'echo "$*" > "$BUS"; exit "${BUS_EXIT:-0}"')

    def run(*args, **env):
        result = subprocess.run(
            [str(SCRIPT), *args],
            cwd=app,
            capture_output=True,
            text=True,
            env={
                "PATH": f"{bin_dir}:/usr/bin:/bin",
                "HOME": str(tmp_path),
                "RECORD": str(tmp_path / "record"),
                "PIP": str(tmp_path / "pip"),
                "BUS": str(tmp_path / "bus"),
                "TEST_IN_RUNTIME_PYTEST": str(tmp_path / "ready"),
                **env,
            },
        )
        record = tmp_path / "record"
        result.asked = record.read_text().splitlines() if record.exists() else None
        return result

    run.path = tmp_path
    run.app = app
    return run


def test_pytest_runs_in_the_app_with_the_checkout_and_a_session(world):
    result = world("de.nexumia.Test", "-k", "one test", "tests/test_x.py")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "bus=test\n"
    runner = ROOT / "scripts/runtime-test"
    assert result.asked == [
        "run",
        "--socket=x11",
        f"--filesystem={world.app}:ro",
        f"--filesystem={world.path / 'ready'}:ro",
        f"--filesystem={runner}:ro",
        f"--cwd={world.app}",
        f"--env=PYTHONPATH={world.path / 'ready'}",
        "--env=PYTHONDONTWRITEBYTECODE=1",
        "--env=PHOSH_TOOLKIT_TEST_KEYRING=memory",
        "--command=python3",
        "de.nexumia.Test",
        f"{runner}/run_pytest.py",
        "-p",
        "no:cacheprovider",
        "-k",
        "one test",
        "tests/test_x.py",
    ]
    assert "--system" in (world.path / "bus").read_text()
    assert not (world.path / "pip").exists()


def test_flatpak_runs_with_a_home_of_its_own_that_is_removed(world):
    """The app's ~/.var/app/<id> holds the user's data: out of reach."""
    result = world("de.nexumia.Test", TESTS_EXIT="1")
    home = Path((world.path / "record.home").read_text().strip())
    assert home != world.path and world.path not in home.parents
    assert not home.exists()
    installation = (world.path / "record.installation").read_text().strip()
    assert installation == f"{world.path}/.local/share/flatpak"
    assert not (world.path / ".var").exists()
    assert result.returncode == 1


def test_an_installation_named_by_the_environment_is_kept(world):
    world("de.nexumia.Test", FLATPAK_USER_DIR="/somewhere/flatpak")
    assert (world.path / "record.installation").read_text().strip() == "/somewhere/flatpak"
    world("de.nexumia.Test", XDG_DATA_HOME="/data")
    assert (world.path / "record.installation").read_text().strip() == "/data/flatpak"


def test_without_dbus_send_it_says_so(world):
    tools = world.path / "tools"
    tools.mkdir()
    for name in ("bash", "dirname"):
        (tools / name).symlink_to(f"/usr/bin/{name}")
    (world.path / "bin/dbus-send").unlink()
    result = world("de.nexumia.Test", PATH=f"{world.path / 'bin'}:{tools}")
    assert result.returncode == 1 and result.asked is None
    assert "dbus-send is missing" in result.stderr
    assert "dbus-daemon" not in result.stderr


def test_the_result_of_the_tests_is_the_result(world):
    assert world("de.nexumia.Test", TESTS_EXIT="1").returncode == 1


def test_a_toolkit_checkout_goes_before_the_bundle(world):
    toolkit = world.path / "toolkit"
    result = world("--toolkit", str(toolkit), "de.nexumia.Test")
    assert f"--env=PYTHONPATH={toolkit}/lib:{world.path / 'ready'}" in result.asked
    assert f"--filesystem={toolkit}:ro" in result.asked
    assert f"--env=TEST_IN_RUNTIME_TOOLKIT={toolkit}/lib" in result.asked


def test_a_folder_that_is_no_toolkit_is_refused(world):
    result = world("--toolkit", str(world.app), "de.nexumia.Test")
    assert result.returncode == 2 and result.asked is None
    assert "no lib/phosh_toolkit" in result.stderr


def test_an_app_that_is_not_installed(world):
    result = world("de.nexumia.Other")
    assert result.returncode == 1 and result.asked is None
    assert "de.nexumia.Other is not installed" in result.stderr


def test_without_a_system_bus_that_answers_it_says_how_to_start_one(world):
    """Also a socket that a stopped bus left behind."""
    result = world("de.nexumia.Test", BUS_EXIT="1")
    assert result.returncode == 1 and result.asked is None
    assert "dbus-daemon --system --fork" in result.stderr


@pytest.mark.parametrize("args", [(), ("-k", "x"), ("--toolkit",)])
def test_a_wrong_call(world, args):
    result = world(*args)
    assert result.returncode == 2 and result.asked is None
    assert result.stderr.startswith("usage: ")


def test_pytest_is_downloaded_once_at_the_pinned_versions(world):
    cache = world.path / "cache"
    for _ in range(2):
        result = world("de.nexumia.Test", TEST_IN_RUNTIME_PYTEST="", XDG_CACHE_HOME=str(cache))
        assert result.returncode == 0, result.stderr
    (folder,) = (cache / "phosh-toolkit").iterdir()
    assert f"--env=PYTHONPATH={folder}" in result.asked
    (asked,) = (world.path / "pip").read_text().splitlines()
    assert "--no-deps" in asked and "--only-binary=:all:" in asked
    assert asked.endswith(f"-r {ROOT / 'scripts/runtime-test/requirements.txt'}")


def test_every_requirement_is_pinned_exactly():
    lines = (ROOT / "scripts/runtime-test/requirements.txt").read_text().splitlines()
    pins = [line for line in lines if line and not line.startswith("#")]
    assert len(pins) >= 5
    assert all(line.count("==") == 1 and " " not in line for line in pins)


# scripts/runtime-test/run_pytest.py, with the host's Python and pytest.


@pytest.fixture
def started(tmp_path):
    """An app whose pytest settings name its own toolkit, as Cirro's do."""
    app = tmp_path / "app"
    for folder, mark in (("app/toolkit/lib", "own"), ("given/lib", "given")):
        package = tmp_path / folder / "phosh_toolkit"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text(f'MARK = "{mark}"\n')
    (app / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = [".", "toolkit/lib"]\n')
    (app / "helper.py").write_text("")
    (app / "test_it.py").write_text(
        "import os, helper, phosh_toolkit\n"
        "def test_mark(): assert phosh_toolkit.MARK == os.environ['EXPECT']\n"
    )

    def run(expect, **env):
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts/runtime-test/run_pytest.py"), "-q", "-p", "no:cacheprovider"],
            cwd=app,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "EXPECT": expect, "PYTHONDONTWRITEBYTECODE": "1", **env},
        )

    run.path = tmp_path
    return run


def test_without_a_toolkit_the_app_settings_choose_and_the_run_says_which(started):
    result = started("own")
    assert result.returncode == 0, result.stdout
    assert result.stdout.splitlines()[-1] == (
        f"test-in-runtime: phosh_toolkit from {started.path / 'app/toolkit/lib/phosh_toolkit'}"
    )


def test_the_given_toolkit_wins_over_the_app_settings(started):
    lib = started.path / "given/lib"
    result = started("given", TEST_IN_RUNTIME_TOOLKIT=str(lib), PYTHONPATH=str(lib))
    assert result.returncode == 0, result.stdout
    assert result.stdout.splitlines()[-1] == f"test-in-runtime: phosh_toolkit from {lib / 'phosh_toolkit'}"


def test_another_toolkit_than_the_given_one_fails_the_run(started):
    """The tests pass, with a toolkit nobody asked for."""
    other = started.path / "app/toolkit/lib"
    result = started("own", TEST_IN_RUNTIME_TOOLKIT=str(started.path / "given/lib"), PYTHONPATH=str(other))
    assert result.returncode == 1
    assert "1 passed" in result.stdout
    assert "not the toolkit of --toolkit" in result.stderr


def test_failing_tests_fail_the_run(started):
    assert started("nothing").returncode == 1


def test_a_signal_stops_the_tests_and_removes_the_home(world):
    """SIGTERM to the script alone: what it started must not run on."""
    pid_file = world.path / "pid"
    script(
        world.path / "bin/flatpak",
        'if [ "$1" = info ]; then exit 0; fi\n'
        f'echo "$HOME" > "{world.path}/record.home"\n\n'
        # As a service of the run's bus: in a session of its own.
        f'setsid sleep 301 &\nsleep 0.2\npgrep -n -f "sleep 301" > "{world.path}/away"\n'
        f'sleep 300 &\necho $! > "{pid_file}"\nwait',
    )
    process = subprocess.Popen(
        [str(SCRIPT), "de.nexumia.Test"],
        cwd=world.app,
        env={
            "PATH": f"{world.path / 'bin'}:/usr/bin:/bin",
            "HOME": str(world.path),
            "BUS": str(world.path / "bus"),
            "TEST_IN_RUNTIME_PYTEST": str(world.path / "ready"),
        },
    )
    for _ in range(200):
        if pid_file.exists() and pid_file.read_text().strip():
            break
        time.sleep(0.05)
    sleeper = int(pid_file.read_text())
    home = Path((world.path / "record.home").read_text().strip())
    assert home.is_dir()
    process.send_signal(signal.SIGTERM)
    assert process.wait(timeout=20) == 143

    def alive():
        try:
            os.kill(sleeper, 0)
        except ProcessLookupError:
            return False
        return True

    for _ in range(100):
        if not alive():
            break
        time.sleep(0.05)
    assert not alive()
    assert not home.exists()
    away = int((world.path / "away").read_text())
    assert not Path(f"/proc/{away}").exists() or "zombie" in Path(f"/proc/{away}/status").read_text()
