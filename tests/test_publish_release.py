"""scripts/publish-release.sh against a stand-in gh that records its calls.

It does not prove how GitHub itself answers: no pull request releases.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "publish-release.sh"
FILES = ["a.B-aarch64.flatpak", "a.B-sources-aarch64.flatpak", "a.B-sources-x86_64.flatpak",
         "a.B-x86_64.flatpak", "main-phone-light.png", "a.B.json"]
ASSETS = [f"bundles/{name}" for name in FILES]
METAINFO = """<component><releases>
<release version="0.2.0"><description><p>Second.</p><ul><li>A map</li></ul></description></release>
<release version="0.1.0"><description><p>First.</p></description></release>
</releases></component>"""

# $GH_DIR/exists is the tag that has a release. $GH_FAIL names the
# subcommand that fails.
GH = r'''#!/usr/bin/python3
import json, os, sys
from pathlib import Path

args = sys.argv[1:]
root = Path(os.environ["GH_DIR"])
if args[:2] == ["release", "view"]:
    exists = root / "exists"
    sys.exit(0 if exists.exists() and exists.read_text() == args[2] else "release not found")
if args[:1] != ["release"] or args[1] not in ("create", "upload"):
    sys.exit(f"stand-in gh: unexpected call: {args}")
if args[1] == os.environ.get("GH_FAIL"):
    sys.exit("gh: Server Error (HTTP 502)")
notes = None
if "--notes-file" in args:
    at = args.index("--notes-file")
    notes = Path(args[at + 1]).read_text()
    del args[at:at + 2]
with (root / "calls").open("a") as calls:
    calls.write(json.dumps([args[1:], notes]) + "\n")
'''


@pytest.fixture
def root(tmp_path):
    for name in ("bin", "bundles", "temp", "app"):
        (tmp_path / name).mkdir()
    (tmp_path / "bin" / "gh").write_text(GH)
    (tmp_path / "bin" / "gh").chmod(0o755)
    for name in [*FILES, "build.log"]:
        (tmp_path / "bundles" / name).touch()
    (tmp_path / "app" / "release.toml").write_text('metainfo = "a.B.metainfo.xml"\n')
    (tmp_path / "app" / "a.B.metainfo.xml").write_text(METAINFO)
    return tmp_path


def publish(root, tag="v0.2.0", prefix="v", config="app/release.toml", **env):
    env = {**os.environ, "PATH": f"{root}/bin:{os.environ['PATH']}", "GH_DIR": str(root),
           "GH_REPO": "o/app", "TAG": tag, "PREFIX": prefix, "CONFIG": config,
           "RUNNER_TEMP": str(root / "temp"), **env}
    return subprocess.run([str(SCRIPT), "bundles"], cwd=root, env=env,
                          capture_output=True, text=True)


def calls(root):
    """What changed the releases: [arguments, content of the notes file]."""
    path = root / "calls"
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def created(tag, *options):
    return ["create", tag, *ASSETS, "--verify-tag", "--title", tag, *options]


def test_creates_the_release_with_the_notes_of_the_metainfo(root):
    result = publish(root)
    assert result.returncode == 0, result.stderr
    assert calls(root) == [[created("v0.2.0"), "Second.\n\n- A map\n"]]


@pytest.mark.parametrize("config", ["", "release.toml"])
def test_app_without_release_config_gets_generated_notes(root, config):
    result = publish(root, config=config)
    assert result.returncode == 0, result.stderr
    assert calls(root) == [[created("v0.2.0", "--generate-notes"), None]]


def test_version_with_a_suffix_is_a_prerelease(root):
    result = publish(root, "v0.3.0-rc.1")
    assert result.returncode == 0, result.stderr
    assert calls(root) == [[created("v0.3.0-rc.1", "--generate-notes", "--prerelease"), None]]


def test_hyphen_of_the_tag_prefix_is_no_suffix(root):
    result = publish(root, "emptio-v0.1.0", "emptio-v")
    assert result.returncode == 0, result.stderr
    assert calls(root) == [[created("emptio-v0.1.0"), "First.\n"]]


def test_existing_release_only_gets_the_files(root):
    (root / "exists").write_text("v0.2.0")
    result = publish(root)
    assert result.returncode == 0, result.stderr
    assert calls(root) == [[["upload", "v0.2.0", *ASSETS, "--clobber"], None]]


def test_version_missing_in_the_metainfo_releases_nothing(root):
    result = publish(root, "v0.9.0")
    assert result.returncode != 0
    assert "0.9.0" in result.stderr
    assert calls(root) == []


@pytest.mark.parametrize("call", ["create", "upload"])
def test_failed_call_fails_the_job(root, call):
    if call == "upload":
        (root / "exists").write_text("v0.2.0")
    assert publish(root, GH_FAIL=call).returncode != 0
    assert calls(root) == []


def test_workflow_runs_the_script_of_its_own_commit():
    text = (ROOT / ".github/workflows/flatpak.yml").read_text()
    job = text[text.index("\n  release:\n    name:"):text.index("\n  nightly:\n    name:")]
    assert "ref: ${{ inputs.toolkit-ref || job.workflow_sha }}" in job
    assert "run: .phosh-toolkit/scripts/publish-release.sh bundles\n" in job
    for name in ("GH_TOKEN", "GH_REPO", "TAG", "PREFIX", "CONFIG"):
        assert f"\n          {name}: ${{{{" in job
