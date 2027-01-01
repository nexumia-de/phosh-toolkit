"""scripts/claude-memory.sh and scripts/rules-check.sh with a fake HOME."""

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
    for name in ("scripts/claude-memory.sh", "scripts/rules-check.sh", "agents/core.md"):
        (toolkit / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, toolkit / name)
    home = tmp_path / "home"
    home.mkdir()

    def run(script):
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
        return subprocess.run(
            ["bash", str(toolkit / "scripts" / script)],
            env={**env, "HOME": str(home)},
            capture_output=True,
            text=True,
        )

    return toolkit, home / ".claude" / "CLAUDE.md", run


def import_line(toolkit):
    return "@" + str(toolkit / "agents/core.md").replace(" ", "\\ ")


def test_creates_the_file_once(fake):
    toolkit, memory, run = fake
    assert run("claude-memory.sh").returncode == 0
    first = memory.read_text()
    assert first.splitlines()[1] == import_line(toolkit)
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
    assert lines[3] == import_line(toolkit)
    assert len(lines) == 5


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
    run("claude-memory.sh")
    assert run("rules-check.sh").returncode == 0
    memory.write_text("@/gone/agents/core.md\n")
    assert run("rules-check.sh").returncode == 1
    (toolkit / "agents/core.md").unlink()
    assert "MISSING" in run("rules-check.sh").stdout
