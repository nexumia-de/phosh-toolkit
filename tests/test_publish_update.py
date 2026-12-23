"""scripts/publish-update.sh against a local origin and a stand-in gh."""

import json
import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "publish-update.sh"

# Logs every call; "existing" holds the answer to the pull request lookup
# (after --jq), "closer" who closed pull request 1, "issues" the
# repository's issues (JSON). With "refusal" the pull request is refused
# with that message, printed as gh does: answer on stdout, message on stderr.
GH = """\
#!/usr/bin/env bash
echo "$*" >> "$GH_LOG"
case "$*" in
    *"/issues -f state="*) cat "$GH_DIR/issues" 2>/dev/null || echo "[]" ;;
    *"state=all"*) cat "$GH_DIR/existing" 2>/dev/null ;;
    *"/issues/1 "*) cat "$GH_DIR/closer" ;;
    *"state=open"*) echo "3 update-main-1234567"; echo "4 update-other"; echo "5 update-main-abcdef0" ;;
    *pulls/5/commits*) echo deadbeef ;;
    *"/issues"*"-f title="*) echo "https://example.invalid/issues/7" ;;
    *"/pulls -f title="*)
        if [[ -e $GH_DIR/refusal ]]; then
            echo "{\\"message\\":\\"$(<"$GH_DIR/refusal")\\",\\"status\\":\\"403\\"}"
            echo "gh: $(<"$GH_DIR/refusal") (HTTP 403)" >&2
            exit 1
        fi
        echo "9 bot https://example.invalid/pull/9" ;;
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


REFUSAL = "GitHub Actions is not permitted to create or approve pull requests."
MARKER = "<!-- update-check: main app.yml -->"


def issue(number, state, body, closer=None):
    return {"number": number, "state": state, "body": body,
            "user": {"login": "github-actions[bot]"},
            "closed_by": closer and {"login": closer}}


def expected_branch(root):
    """The branch bump() leads to: it follows from the content."""
    seed = root / "seed"
    bump(seed)
    git(seed, "add", "-A")
    return f"update-main-{git(seed, 'write-tree')[:7]}"


def issue_writes(root):
    log = (root / "gh.log").read_text()
    return [line for line in log.splitlines() if "/issues" in line and "-f title=" in line]


def test_opens_an_issue_when_actions_may_not_open_pull_requests(repos):
    (repos / "refusal").write_text(REFUSAL)
    # Neither another manifest's issue nor a pull request that quotes the marker.
    (repos / "issues").write_text(json.dumps([
        issue(4, "open", "<!-- update-check: main other.yml -->"),
        issue(5, "open", MARKER) | {"pull_request": {}},
        issue(6, "closed", f"{MARKER} `update-main-0000000`", "maintainer"),
    ]))
    result = publish(repos, bump)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "::warning::" in result.stdout
    assert "https://example.invalid/issues/7" in result.stdout
    branch = expected_branch(repos)
    assert branch in branches(repos)
    log = (repos / "gh.log").read_text()
    [write] = issue_writes(repos)
    assert write.startswith("api repos/o/app/issues ")
    assert "app: Update to 2" in write
    assert MARKER in log
    assert f"/o/app/compare/main...{branch}" in log
    assert "PATCH" not in log  # nothing is superseded yet


def test_a_newer_update_moves_the_open_issue_on(repos):
    (repos / "refusal").write_text(REFUSAL)
    (repos / "issues").write_text(json.dumps(
        [issue(4, "open", f"`update-main-0000000` {MARKER}")]))
    result = publish(repos, bump)
    assert result.returncode == 0, result.stdout + result.stderr
    [write] = issue_writes(repos)
    assert "PATCH repos/o/app/issues/4 " in write


@pytest.mark.parametrize("state, closer", [("open", None), ("closed", "maintainer")])
def test_an_issue_for_the_same_update_is_left_alone(repos, state, closer):
    (repos / "refusal").write_text(REFUSAL)
    (repos / "issues").write_text(json.dumps(
        [issue(4, state, f"`{expected_branch(repos)}` {MARKER}", closer)]))
    result = publish(repos, bump)
    assert result.returncode == 0, result.stdout + result.stderr
    assert issue_writes(repos) == []


def test_another_refusal_still_fails_the_run(repos):
    (repos / "refusal").write_text("Resource not accessible by personal access token")
    result = publish(repos, bump)
    assert result.returncode != 0
    assert "Resource not accessible" in result.stderr
    assert issue_writes(repos) == []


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
