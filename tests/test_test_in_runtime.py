"""scripts/test-in-runtime.sh with stand-ins for flatpak, pip, the bus
and the X server: what it asks flatpak to run."""

import os
import socket
import subprocess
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
        'printf "%s\\n" "$@" > "$RECORD"; echo "bus=$DBUS_SESSION_BUS_ADDRESS"; exit "${TESTS_EXIT:-0}"',
    )
    script(bin_dir / "dbus-run-session", 'shift; DBUS_SESSION_BUS_ADDRESS=test exec "$@"')
    script(bin_dir / "xvfb-run", 'shift; exec "$@"')
    # pip: what it was asked, and a pytest where it was told to put one.
    script(
        bin_dir / "python3",
        'echo "$*" >> "$PIP"\nwhile [ $# -gt 0 ]; do\n'
        '  if [ "$1" = --target ]; then mkdir -p "$2/pytest"; fi\n  shift\ndone',
    )
    bus = socket.socket(socket.AF_UNIX)
    bus.bind(str(tmp_path / "bus"))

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
                "DBUS_SYSTEM_BUS_SOCKET": str(tmp_path / "bus"),
                "TEST_IN_RUNTIME_PYTEST": str(tmp_path / "ready"),
                **env,
            },
        )
        record = tmp_path / "record"
        result.asked = record.read_text().splitlines() if record.exists() else None
        return result

    run.path = tmp_path
    run.app = app
    yield run
    bus.close()


def test_pytest_runs_in_the_app_with_the_checkout_and_a_session(world):
    result = world("de.nexumia.Test", "-k", "one test", "tests/test_x.py")
    assert result.returncode == 0, result.stderr
    assert result.stdout == "bus=test\n"
    assert result.asked == [
        "run",
        "--socket=x11",
        "--socket=session-bus",
        f"--filesystem={world.app}",
        f"--filesystem={world.path / 'ready'}:ro",
        f"--cwd={world.app}",
        f"--env=PYTHONPATH={world.path / 'ready'}",
        "--env=PYTHONDONTWRITEBYTECODE=1",
        "--env=PHOSH_TOOLKIT_TEST_KEYRING=memory",
        "--command=python3",
        "de.nexumia.Test",
        "-m",
        "pytest",
        "-p",
        "no:cacheprovider",
        "-k",
        "one test",
        "tests/test_x.py",
    ]
    assert not (world.path / "pip").exists()


def test_the_result_of_the_tests_is_the_result(world):
    assert world("de.nexumia.Test", TESTS_EXIT="1").returncode == 1


def test_a_toolkit_checkout_goes_before_the_bundle(world):
    toolkit = world.path / "toolkit"
    result = world("--toolkit", str(toolkit), "de.nexumia.Test")
    assert f"--env=PYTHONPATH={toolkit}/lib:{world.path / 'ready'}" in result.asked
    assert f"--filesystem={toolkit}:ro" in result.asked


def test_a_folder_that_is_no_toolkit_is_refused(world):
    result = world("--toolkit", str(world.app), "de.nexumia.Test")
    assert result.returncode == 2 and result.asked is None
    assert "no lib/phosh_toolkit" in result.stderr


def test_an_app_that_is_not_installed(world):
    result = world("de.nexumia.Other")
    assert result.returncode == 1 and result.asked is None
    assert "de.nexumia.Other is not installed" in result.stderr


def test_without_a_system_bus_it_says_how_to_start_one(world):
    result = world("de.nexumia.Test", DBUS_SYSTEM_BUS_SOCKET=str(world.path / "none"))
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
