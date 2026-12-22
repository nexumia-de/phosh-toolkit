"""scripts/publish-update.sh against a local origin and a stand-in gh."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "publish-update.sh"

# Logs every call; "existing" holds the answer to the pull request lookup
# (after --jq), "closer" who closed pull request 1.
GH = """\
#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$*" in
    *"state=all"*) cat "$GH_DIR/existing" 2>/dev/null ;;
    *"/issues/1 "*) cat "$GH_DIR/closer" ;;
    *"state=open"*) echo "3 update-main-1234567"; echo "4 update-other"; echo "5 update-main-abcdef0" ;;
    *pulls/5/commits*) echo deadbeef ;;
    *"-f title="*) echo "9 bot https://example.invalid/pull/9" ;;
esac
exit 0
"""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repos(tmp_path, monkeypatch):
    for key in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{key}_NAME", "t")
        monkeypatch.setenv(f"GIT_{key}_EMAIL", "t@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    seed = tmp_path / "seed"
    git(tmp_path, "init", "-q", "-b", "main", str(seed))
    (seed / "app.yml").write_text(
        "app-id: a.B\nversion: 1\nmodules:\n  - modules/lib.json\n")
    (seed / "modules").mkdir()
    (seed / "modules" / "lib.json").write_text(
        '/* lib */ {"name": "lib", // a comment\n'
        ' "sources": ["src.yaml", "https://x//y.json"]}\n')
    (seed / "modules" / "src.yaml").write_text("- url: a\n")
    (seed / "a.B.metainfo.xml").write_text("<component/>\n")
    (seed / "build.sh").write_text("true\n")
    (seed / "package.json").write_text("{}\n")
    (seed / ".github").mkdir()
    (seed / ".github" / "ci.yml").write_text("on: push\n")
    git(seed, "add", "-A")
    git(seed, "commit", "-qm", "first")
    git(tmp_path, "clone", "-q", "--bare", str(seed), "origin.git")
    for name in ("checker", "publisher"):
        git(tmp_path, "clone", "-q", "--depth=1",
            f"file://{tmp_path}/origin.git", name)
    (tmp_path / "bin").mkdir()
    gh = tmp_path / "bin" / "gh"
    gh.write_text(GH)
    gh.chmod(0o755)
    return tmp_path


def publish(root, change):
    checker = root / "checker"
    base = git(checker, "rev-parse", "HEAD")
    change(checker)
    git(checker, "add", "-A")
    git(checker, "commit", "-qm", "app: Update to 2")
    git(checker, "bundle", "create", str(root / "update.bundle"), f"{base}..HEAD")
    env = dict(os.environ, BUNDLE=str(root / "update.bundle"), BASE="main",
               BASE_SHA=base, MANIFEST="app.yml", GITHUB_REPOSITORY="o/app", GH_TOKEN="x",
               RUN_URL="https://example.invalid/run", GH_DIR=str(root),
               GH_LOG=str(root / "gh.log"),
               PATH=f"{root / 'bin'}:{os.environ['PATH']}")
    return subprocess.run([str(SCRIPT)], cwd=root / "publisher", env=env,
                          capture_output=True, text=True)


def branches(root):
    return git(root / "origin.git", "branch", "--format=%(refname:short)").split()


def bump(repo):
    (repo / "app.yml").write_text("version: 2\n")


def test_opens_pull_request_and_closes_superseded(repos):
    result = publish(repos, bump)
    assert result.returncode == 0, result.stdout + result.stderr
    tree = git(repos / "checker", "rev-parse", "HEAD^{tree}")
    assert f"update-main-{tree[:7]}" in branches(repos)
    log = (repos / "gh.log").read_text()
    assert "title=app: Update to 2" in log
    assert "PATCH repos/o/app/pulls/3 " in log
    assert "pulls/4" not in log  # not a checker branch
    assert "PATCH repos/o/app/pulls/5" not in log  # someone else committed


@pytest.mark.parametrize("state", ["open false", "closed true"])
def test_existing_pull_request_is_left_alone(repos, state):
    (repos / "existing").write_text(f"1 {state} bot https://example.invalid/pull/1\n")
    result = publish(repos, bump)
    assert result.returncode == 0, result.stderr
    assert "exists already" in result.stdout
    assert branches(repos) == ["main"]


@pytest.mark.parametrize("closer, opened", [("bot", True), ("maintainer", False)])
def test_closed_pull_request_blocks_only_when_a_maintainer_closed_it(
        repos, closer, opened):
    (repos / "existing").write_text("1 closed false bot https://example.invalid/pull/1\n")
    (repos / "closer").write_text(f"{closer}\n")
    result = publish(repos, bump)
    assert result.returncode == 0, result.stderr
    assert (len(branches(repos)) == 2) is opened
    assert ("-f title=" in (repos / "gh.log").read_text()) is opened


@pytest.mark.parametrize("change", [
    lambda repo: (repo / ".github" / "ci.yml").write_text("on: workflow_dispatch\n"),
    lambda repo: (repo / "new.sh").write_text("true\n"),
    lambda repo: (repo / "app.yml").unlink(),
    lambda repo: (repo / "app.yml").chmod(0o755),
])
def test_refuses_other_changes(repos, change):
    result = publish(repos, change)
    assert result.returncode == 1
    assert "Refusing" in result.stdout
    assert branches(repos) == ["main"]


def test_publishes_included_files_and_appstream(repos):
    def change(repo):
        for name in ("modules/lib.json", "modules/src.yaml", "a.B.metainfo.xml"):
            with (repo / name).open("a") as file:
                file.write("\n")

    result = publish(repos, change)
    assert result.returncode == 0, result.stdout + result.stderr
    assert len(branches(repos)) == 2


@pytest.mark.parametrize("name", ["build.sh", "package.json"])
def test_refuses_files_the_manifest_does_not_include(repos, name):
    result = publish(repos, lambda repo: (repo / name).write_text("changed\n"))
    assert result.returncode == 1
    assert f"change to {name}" in result.stdout
    assert branches(repos) == ["main"]


@pytest.mark.parametrize("name", ["x\n::stop-commands::y", "x::set-env"])
def test_never_prints_a_path_that_could_be_a_workflow_command(repos, name):
    result = publish(repos, lambda repo: (repo / name).write_text("x\n"))
    assert result.returncode == 1
    assert "a changed path has" in result.stdout
    assert name not in result.stdout + result.stderr
    assert branches(repos) == ["main"]


def test_unreadable_include_keeps_its_includes_refused(repos):
    with (repos / "checker" / "modules" / "lib.json").open("a") as file:
        file.write("not json\n")
    git(repos / "checker", "commit", "-qam", "broken")
    git(repos / "checker", "push", "-q", "origin", "HEAD:main")
    git(repos / "publisher", "pull", "-q")

    def change(repo):
        for name in ("modules/lib.json", "modules/src.yaml"):
            with (repo / name).open("a") as file:
                file.write("\n")

    result = publish(repos, change)
    assert result.returncode == 1
    assert "change to modules/src.yaml" in result.stdout
