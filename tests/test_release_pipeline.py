"""What guards a release: the tag's commit, the release branch, the workflows."""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
BOT = "bot@example.invalid"
# Logs its arguments and prints what the API would answer after --jq.
GH = '#!/usr/bin/env bash\necho "$*" >> "$GH_LOG"\n[[ ! -e $GH_FAIL ]] || exit 1\ncat "$GH_ANSWER"\n'


def git(cwd, *args, email=BOT):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", f"user.email={email}", *args],
        cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def gh(tmp_path, monkeypatch):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "gh").write_text(GH)
    (tmp_path / "bin" / "gh").chmod(0o755)
    (tmp_path / "answer").write_text("")
    monkeypatch.setenv("PATH", f"{tmp_path}/bin:{os.environ['PATH']}")
    monkeypatch.setenv("GH_LOG", str(tmp_path / "log"))
    monkeypatch.setenv("GH_ANSWER", str(tmp_path / "answer"))
    monkeypatch.setenv("GH_FAIL", str(tmp_path / "fail"))
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/app")
    return tmp_path


def run(script, *args, cwd=ROOT, **env):
    return subprocess.run([str(ROOT / "scripts" / script), *args], cwd=cwd,
                          env={**os.environ, **env}, capture_output=True, text=True)


# check-release-commit.sh


def check_commit(gh, status):
    (gh / "answer").write_text(status)
    return run("check-release-commit.sh", GITHUB_SHA="abc", GITHUB_REF_NAME="v1.0.0",
               DEFAULT_BRANCH="phosh")


@pytest.mark.parametrize("status", ["behind\n", "identical\n"])
def test_merged_commit_is_released(gh, status):
    assert check_commit(gh, status).returncode == 0
    assert "repos/o/app/compare/phosh...abc" in (gh / "log").read_text()


@pytest.mark.parametrize("status", ["ahead\n", "diverged\n", ""])
def test_commit_off_the_default_branch_is_refused(gh, status):
    result = check_commit(gh, status)
    assert result.returncode == 1
    assert "::error::Tag v1.0.0" in result.stdout


def test_failed_question_refuses_the_release(gh):
    (gh / "fail").touch()
    assert check_commit(gh, "behind\n").returncode != 0


# push-release-branch.sh


@pytest.fixture
def clone(gh):
    """A clone with the release commit on HEAD, not pushed yet."""
    git(gh, "init", "-q", "-b", "main", "seed")
    git(gh / "seed", "commit", "-q", "--allow-empty", "-m", "first")
    git(gh, "clone", "-q", "--bare", "seed", "origin.git")
    git(gh, "clone", "-q", "origin.git", "work")
    git(gh / "work", "commit", "-q", "--allow-empty", "-m", "Release v0.2.0")
    return gh / "work"


def push(clone):
    return run("push-release-branch.sh", "main", "release/v0.2.0", cwd=clone)


def pushed(clone):
    return git(clone, "ls-remote", "origin", "refs/heads/release/v0.2.0").partition("\t")[0]


def earlier_run(gh, clone):
    """An older release commit on the release branch."""
    git(clone, "push", "-q", "origin", "main:refs/heads/release/v0.2.0")
    (gh / "answer").write_text(f"{BOT}\n")
    return pushed(clone)


def test_first_push(clone):
    result = push(clone)
    assert result.returncode == 0, result.stderr
    assert pushed(clone) == git(clone, "rev-parse", "HEAD")


def test_earlier_run_is_replaced(gh, clone):
    earlier_run(gh, clone)
    git(clone, "commit", "-q", "--amend", "--allow-empty", "-m", "newer")
    result = push(clone)
    assert result.returncode == 0, result.stderr
    assert pushed(clone) == git(clone, "rev-parse", "HEAD")


def test_manual_edits_are_kept(gh, clone):
    old = earlier_run(gh, clone)
    (gh / "answer").write_text(f"{BOT}\nperson@example.invalid\n")
    result = push(clone)
    assert result.returncode == 3
    assert "manual edits" in result.stdout
    assert pushed(clone) == old


def test_unknown_authors_stop_the_push(gh, clone):
    old = earlier_run(gh, clone)
    (gh / "fail").touch()
    assert push(clone).returncode not in (0, 3)
    assert pushed(clone) == old


def test_push_during_the_check_is_kept(gh, clone):
    earlier_run(gh, clone)
    # Somebody pushes while the authors are looked up.
    git(gh, "clone", "-q", "-b", "release/v0.2.0", "origin.git", "other")
    git(gh / "other", "commit", "-q", "--allow-empty", "-m", "edit")
    edit = git(gh / "other", "rev-parse", "HEAD")
    with (gh / "bin" / "gh").open("a") as script:
        script.write(f"git -C '{gh}/other' push -q origin release/v0.2.0\n")
    assert push(clone).returncode not in (0, 3)
    assert pushed(clone) == edit


# The workflows and the files they rely on


@pytest.mark.parametrize("name", ["flatpak.yml", "release.yml", "update-check.yml"])
def test_reusable_workflows_use_pipefail(name):
    """GitHub's default shell has no pipefail, "shell: bash" has."""
    text = (WORKFLOWS / name).read_text()
    assert re.search(r"(?m)^defaults:\n  run:\n    shell: bash$", text)


def test_release_tag_is_checked_before_the_build():
    text = (WORKFLOWS / "flatpak.yml").read_text()
    precheck = text[text.index("\n  precheck:"):text.index("\n  reuse:")]
    step = precheck[precheck.index("- name: Check that the release tag"):]
    condition = re.search(r"(?m)^        if: (.*)$", step)[1]
    assert step.index("check-release-commit.sh") < step.index("\n\n")
    # Exactly the runs whose job "release" publishes.
    release = text[text.index("\n  release:\n    name:"):]
    assert re.search(r"(?m)^    if: (.*)$", release)[1] == condition


def test_bundles_are_uploaded_before_npm_runs():
    text = (WORKFLOWS / "flatpak.yml").read_text()
    assert text.index("-sources-${{ matrix.arch }}.flatpak\n          ret") < text.index("npm ci")


def test_npm_packages_come_from_the_lockfile():
    for path in WORKFLOWS.glob("*.yml"):
        assert "npm install" not in path.read_text(), path.name
    wanted = json.loads((ROOT / "scripts/package.json").read_text())["dependencies"]
    packages = json.loads((ROOT / "scripts/package-lock.json").read_text())["packages"]
    assert packages.pop("")["dependencies"] == wanted
    for name, package in packages.items():
        assert package["resolved"].startswith("https://registry.npmjs.org/"), name
        assert package["integrity"].startswith("sha512-"), name


def test_tag_ruleset_keeps_release_tags():
    ruleset = json.loads((ROOT / ".github/rulesets/tags.json").read_text())
    assert (ruleset["target"], ruleset["enforcement"]) == ("tag", "active")
    assert ruleset["conditions"]["ref_name"]["include"] == ["refs/tags/v*", "refs/tags/*-v*"]
    # Not "creation": the release workflows make the tags.
    assert {r["type"] for r in ruleset["rules"]} == {"deletion", "non_fast_forward", "update"}
