"""scripts/apt-install.sh with stand-ins for dpkg-query, sudo and apt-get."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).parent.parent / "scripts" / "apt-install.sh"


@pytest.fixture
def run(tmp_path):
    def script(name, text):
        path = tmp_path / name
        path.write_text(f"#!/bin/sh\n{text}\n")
        path.chmod(0o755)

    script("dpkg-query", 'case $3 in here*) printf "install ok installed" ;; *) exit 1 ;; esac')
    script("apt-get", 'echo "apt-get $*"')
    script("sudo", 'exec "$@"')

    def run(*packages):
        return subprocess.run(
            ["bash", str(SCRIPT), *packages],
            env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
            capture_output=True,
            text=True,
        )

    return run


def test_only_missing_packages_are_installed(run):
    result = run("here-a", "gone-b", "here-c")
    assert result.returncode == 0, result.stderr
    install = result.stdout.splitlines()[-1]
    assert install.endswith("--no-install-recommends gone-b")


def test_nothing_missing_does_not_touch_apt(run):
    result = run("here-a", "here-b")
    assert result.returncode == 0
    assert "apt-get" not in result.stdout


def test_no_package_is_a_usage_error(run):
    assert run().returncode == 2
