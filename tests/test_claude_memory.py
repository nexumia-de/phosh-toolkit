"""The user memory block, its self-check and what calls them, with a fake HOME."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent


@pytest.fixture
def fake(tmp_path):
    """A toolkit checkout beside a repository, and an empty HOME."""
    toolkit = tmp_path / "work space" / "phosh-toolkit"
    for name in ("setup.sh", "examples/check.sh", "scripts/claude-memory.sh",
                 "scripts/rules-check.sh", "agents/core.md", "agents/gtk-app.md"):
        (toolkit / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, toolkit / name)
    home = tmp_path / "home"
    home.mkdir()

    def run(script, cwd=tmp_path, **extra):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        return subprocess.run(
            ["bash", str(toolkit / "scripts" / script)],
            env={**env, "HOME": str(home), **extra},
            cwd=cwd,
            capture_output=True,
            text=True,
        )

    return toolkit, home / ".claude" / "CLAUDE.md", run


def import_line(toolkit):
    return "@" + str(toolkit / "agents/core.md").replace(" ", "\\ ")


def block(memory):
    lines = memory.read_text().splitlines()
    begin = next(i for i, line in enumerate(lines) if "phosh-toolkit:begin" in line)
    return lines[begin:]


def test_creates_the_file_once(fake):
    toolkit, memory, run = fake
    assert run("claude-memory.sh").returncode == 0
    first = memory.read_text()
    assert import_line(toolkit) in first.splitlines()
    assert [line for line in first.splitlines() if line.startswith("@")] == [import_line(toolkit)]
    assert "own\nAGENTS.md wins" in first
    assert f"read `{toolkit}/agents/gtk-app.md` first" in first
    assert run("claude-memory.sh").returncode == 0
    assert memory.read_text() == first


def test_keeps_other_content_and_replaces_a_stale_block(fake):
    toolkit, memory, run = fake
    memory.parent.mkdir()
    memory.write_text("# Mine\n")
    run("claude-memory.sh")
    memory.write_text(memory.read_text().replace(import_line(toolkit), "@/old/agents/core.md") + "after\n")
    run("claude-memory.sh")
    lines = memory.read_text().splitlines()
    assert lines[:2] == ["# Mine", "after"]
    assert "phosh-toolkit:begin" in lines[2] and lines[-1] == "<!-- phosh-toolkit:end -->"
    assert lines[-2] == import_line(toolkit)
    assert "@/old/agents/core.md" not in lines


def test_crlf_file_keeps_one_block(fake):
    toolkit, memory, run = fake
    run("claude-memory.sh")
    memory.write_bytes(b"mine\r\n" + memory.read_bytes().replace(b"\n", b"\r\n"))
    assert run("rules-check.sh").returncode == 0
    run("claude-memory.sh")
    text = memory.read_bytes()
    assert text.count(b"phosh-toolkit:begin") == 1
    assert text.startswith(b"mine\r\n")


def test_symlink_and_missing_final_newline(fake, tmp_path):
    _, memory, run = fake
    target = tmp_path / "dotfile"
    target.write_text("no newline")
    memory.parent.mkdir()
    memory.symlink_to(target)
    assert run("claude-memory.sh").returncode == 0
    assert memory.is_symlink()
    assert target.read_text().splitlines()[0] == "no newline"
    assert block(target)[0].startswith("<!-- phosh-toolkit:begin")


def test_empty_home_is_refused(fake):
    *_, run = fake
    result = run("claude-memory.sh", HOME="")
    assert result.returncode == 1
    assert "HOME is empty" in result.stderr


def test_rules_check_wants_the_gtk_rules_of_a_gtk_app(fake, tmp_path):
    toolkit, memory, run = fake
    app = tmp_path / "app"
    (app / "linux").mkdir(parents=True)
    (app / "linux/AGENTS.md").write_text("@../../phosh-toolkit/agents/gtk-app.md\n")
    run("claude-memory.sh")
    result = run("rules-check.sh", cwd=app)
    assert result.returncode == 1
    assert f"read {toolkit}/agents/gtk-app.md" in result.stdout
    memory.write_text(memory.read_text() + import_line(toolkit).replace("core.md", "gtk-app.md") + "\n")
    assert run("rules-check.sh", cwd=app).returncode == 0
    (toolkit / "agents/gtk-app.md").unlink()
    assert "MISSING" in run("rules-check.sh", cwd=app).stdout


@pytest.mark.parametrize(
    "extra, written",
    [({}, True), ({"SETUP_PROFILE": "ci"}, False), ({"SKIP_CLAUDE_MEMORY": "1"}, False)],
)
def test_setup_writes_the_memory(fake, tmp_path, extra, written):
    toolkit, memory, run = fake
    # Every package counts as installed, so nothing is installed.
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, text in (("dpkg-query", "printf 'install ok installed'"), ("sudo", 'exec "$@"')):
        (stubs / name).write_text(f"#!/bin/sh\n{text}\n")
        (stubs / name).chmod(0o755)
    env = {"PATH": f"{stubs}:{os.environ['PATH']}", "SKIP_FLATHUB": "1", **extra}
    result = run("../setup.sh", **env)
    assert result.returncode == 0, result.stderr
    assert memory.exists() == written


def test_example_check_runs_the_ruleset_check_where_the_pin_has_it(fake, tmp_path):
    toolkit, *_ = fake
    text = (toolkit / "examples/check.sh").read_text()
    start = text.index("if [[ -x $toolkit/scripts/check-ruleset.py ]]")
    snippet = "set -e\n" + text[start : text.index("\nfi\n", start) + 4]

    def run():
        return subprocess.run(
            ["bash", "-c", snippet], env={**os.environ, "toolkit": str(tmp_path / "pin")},
            capture_output=True, text=True,
        )

    assert (run().returncode, run().stdout) == (0, "")
    script = tmp_path / "pin/scripts/check-ruleset.py"
    script.parent.mkdir(parents=True)
    script.write_text("#!/bin/sh\necho ran; exit 1\n")
    script.chmod(0o755)
    assert (run().returncode, run().stdout) == (1, "ran\n")


def test_unpaired_marker_leaves_the_file_alone(fake):
    _, memory, run = fake
    memory.parent.mkdir()
    text = "<!-- phosh-toolkit:begin (written by scripts/claude-memory.sh) -->\nmine\n"
    memory.write_text(text)
    assert run("claude-memory.sh").returncode == 1
    assert memory.read_text() == text


def test_rules_check(fake):
    toolkit, memory, run = fake
    before = run("rules-check.sh")
    assert before.returncode == 1
    assert "read " in before.stdout
    assert "gtk-app" not in before.stdout
    run("claude-memory.sh")
    assert run("rules-check.sh").returncode == 0
    memory.write_text("@/gone/agents/core.md\n")
    assert run("rules-check.sh").returncode == 1
    (toolkit / "agents/core.md").unlink()
    assert "MISSING" in run("rules-check.sh").stdout
