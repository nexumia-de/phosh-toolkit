"""scripts/test-session.sh with stand-ins for the session bus and the
display. What a real document portal does is in docs/check-command.md."""

import os
import subprocess
from pathlib import Path

import pytest

SESSION = Path(__file__).parent.parent / "scripts" / "test-session.sh"


def command(path, text):
    path.write_text(f"#!/bin/sh\n{text}\n")
    path.chmod(0o755)


@pytest.fixture
def run(tmp_path):
    """Runs a shell line in the session; the real runtime directory is
    tmp_path/real, private ones are made in tmp_path/tmp."""
    for name in ("bin", "real", "tmp"):
        (tmp_path / name).mkdir()
    command(tmp_path / "bin/dbus-run-session", '[ "$1" = -- ] && shift; echo "bus $XDG_RUNTIME_DIR"; "$@"')
    command(tmp_path / "bin/xvfb-run", '[ "$1" = -a ] && shift; exec "$@"')

    def run(line, *prefix):
        return subprocess.run(
            [*prefix, "bash", str(SESSION), "sh", "-c", line],
            env={
                **os.environ,
                "PATH": f"{tmp_path}/bin:{os.environ['PATH']}",
                "XDG_RUNTIME_DIR": str(tmp_path / "real"),
                "TMPDIR": str(tmp_path / "tmp"),
            },
            capture_output=True,
            text=True,
        )

    return run


def test_bus_and_command_get_a_private_runtime_directory(run, tmp_path):
    result = run('echo "command $XDG_RUNTIME_DIR"; stat -c "mode %a" "$XDG_RUNTIME_DIR"')
    assert result.returncode == 0, result.stderr
    seen = dict(line.split(" ", 1) for line in result.stdout.splitlines())
    # The bus starts the portal, so it needs the directory, too.
    assert seen["bus"] == seen["command"]
    assert Path(seen["bus"]).parent == tmp_path / "tmp"
    assert seen["mode"] == "700"


@pytest.mark.parametrize("status", [0, 3])
def test_the_directory_is_removed_and_the_exit_status_kept(run, tmp_path, status):
    result = run(f'mkdir "$XDG_RUNTIME_DIR/dbus-1"; exit {status}')
    assert result.returncode == status, result.stderr
    assert list((tmp_path / "tmp").iterdir()) == []


def test_files_behind_a_leftover_mount_are_not_deleted(run, tmp_path):
    """Deleting through the document portal's mount deletes the user's
    own files. A tmpfs stands in for the mount."""
    namespace = ["unshare", "--user", "--map-root-user", "--mount"]
    if subprocess.run([*namespace, "true"], capture_output=True).returncode:
        pytest.skip("no user namespaces here")
    documents = tmp_path / "documents"
    documents.mkdir()
    outer = (
        f'mount -t tmpfs none "{documents}" && touch "{documents}/letter" || exit 9\n'
        'bash "$@"; status=$?\n'
        f'[ -e "{documents}/letter" ] && echo kept\n'
        "exit $status"
    )
    result = run(
        f'mkdir "$XDG_RUNTIME_DIR/doc" && mount --bind "{documents}" "$XDG_RUNTIME_DIR/doc"',
        *namespace, "sh", "-c", outer,
    )
    assert "kept" in result.stdout, result.stderr
    assert result.returncode == 0, result.stderr
    assert "not removed" in result.stderr


def test_without_a_command_it_stops():
    result = subprocess.run(["bash", str(SESSION)], capture_output=True, text=True)
    assert result.returncode == 2
    assert "usage" in result.stderr
