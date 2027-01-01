"""scripts/test-in-runtime.sh and the job that runs it, with stand-ins for
flatpak, pip, the buses and the display. That real suites pass in the real
runtime is in docs/runtime-tests.md."""

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "test-in-runtime.sh"
APP = "de.nexumia.MyApp"

# "flatpak info" knows one app; "flatpak run" prints what it was given and
# ends like the tests would.
FLATPAK = f"""
if [ "$1" = info ]; then [ "$2" = {APP} ]; exit; fi
echo "home $HOME"
echo "installation $FLATPAK_USER_DIR"
echo "system bus $DBUS_SYSTEM_BUS_ADDRESS"
echo "data ${{XDG_DATA_HOME-unset}}"
printf 'argument %s\\n' "$@"
exit "$TESTS_END"
"""


def command(path, text):
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


@pytest.fixture
def run(tmp_path):
    for name in ("bin", "home", "tmp", "app"):
        (tmp_path / name).mkdir()
    bin_ = tmp_path / "bin"
    command(bin_ / "flatpak", FLATPAK)
    # All packages are there.
    command(bin_ / "dpkg-query", 'printf "install ok installed"')
    command(bin_ / "python3", 'mkdir -p "$3/bin"; printf "#!/bin/sh\\n" > "$3/bin/pip"; chmod +x "$3/bin/pip"')
    command(bin_ / "dbus-run-session", '[ "$1" = -- ] && shift; exec "$@"')
    command(bin_ / "xvfb-run", '[ "$1" = -a ] && shift; exec "$@"')
    command(bin_ / "dbus-daemon", 'echo unix:path=/stand-in; echo $$; exec sleep 60')

    def run(*args, end=0, **env):
        environment = {
            **os.environ,
            "PATH": f"{bin_}:{os.environ['PATH']}",
            "HOME": str(tmp_path / "home"),
            "TMPDIR": str(tmp_path / "tmp"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "TESTS_END": str(end),
            **env,
        }
        environment.pop("FLATPAK_USER_DIR", None)
        return subprocess.run(["bash", str(SCRIPT), *args], cwd=tmp_path / "app",
                              env=environment, capture_output=True, text=True, timeout=30)

    return run


def seen(result, key):
    return [line.removeprefix(f"{key} ") for line in result.stdout.splitlines()
            if line.startswith(f"{key} ")]


def test_the_checkout_is_tested_with_the_given_arguments(run, tmp_path):
    result = run(APP, "-k", "two words")
    assert result.returncode == 0, result.stderr
    arguments = seen(result, "argument")
    assert arguments[0] == "run"
    assert f"--cwd={tmp_path}/app" in arguments
    assert f"--filesystem={tmp_path}/app" in arguments
    # Apps take the stand-in servers from there.
    assert f"--env=PHOSH_TOOLKIT_TESTS={ROOT}/tests/lib" in arguments
    assert f"--filesystem={ROOT}/tests/lib:ro" in arguments
    after = arguments[arguments.index(APP) + 1:]
    assert after[:2] == ["-m", "pytest"]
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
