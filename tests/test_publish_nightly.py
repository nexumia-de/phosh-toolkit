"""scripts/publish-nightly.sh against a stand-in gh that keeps one release.

It does not prove how GitHub itself answers: no pull request publishes.
"""

import json
import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "publish-nightly.sh"
OLD, NEW = "a" * 40, "b" * 40
APP = [f"a.B.Devel-{part}.flatpak" for part in
       ("aarch64", "sources-aarch64", "sources-x86_64", "x86_64")]

# The release is $GH_DIR/release.json (none: no such release). A call whose
# arguments match $GH_FAIL fails; an upload then stops after one file, and
# with $GH_TRUNCATE it ends well but GitHub has only a part of the files.
GH = r'''#!/usr/bin/python3
import json, os, re, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
line = " ".join(args)
root = Path(os.environ["GH_DIR"])
store = root / "release.json"
with (root / "log").open("a") as log:
    log.write(line + "\n")
release = json.loads(store.read_text()) if store.exists() else None
fail = os.environ.get("GH_FAIL")
fail = bool(fail and re.search(fail, line))


def option(name):
    return args[args.index(name) + 1]


def fields():
    return dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a in ("-f", "-F"))


def save():
    store.write_text(json.dumps(release))


def answer(data):
    subprocess.run(["jq", "-r", option("--jq")], input=json.dumps(data), text=True, check=True)


def add(path, state="uploaded"):
    path = Path(path)
    release["next_id"] += 1
    release["assets"].append({"id": release["next_id"], "name": path.name,
                              "state": state, "content": path.read_text()})


if args[:2] == ["release", "upload"]:
    assert release and release["tag"] == args[2]
    for path in [a for a in args[3:] if a != "--clobber"]:
        same = [a for a in release["assets"] if a["name"] == Path(path).name]
        assert not same or "--clobber" in args
        release["assets"] = [a for a in release["assets"] if a not in same]
        add(path, "starter" if os.environ.get("GH_TRUNCATE") else "uploaded")
        save()
        if fail:
            break
if fail:
    sys.exit("gh: Server Error (HTTP 502)")
if args[:2] == ["release", "upload"]:
    pass
elif args[:2] == ["release", "view"]:
    sys.exit(0 if release and release["tag"] == args[2] else 1)
elif args[:2] == ["release", "create"]:
    assert release is None and "--prerelease" in args
    release = {"tag": args[2], "sha": option("--target"), "title": option("--title"),
               "notes": option("--notes"), "next_id": 0, "assets": []}
    for path in args[3:args.index("--target")]:
        add(path)
    save()
elif args[:2] == ["release", "edit"]:
    release["notes"] = option("--notes")
    save()
elif "/commits/" in line:
    answer({"sha": (root / "head").read_text()})
elif "/git/refs/tags/" in line:
    assert "PATCH" in args and line.count(f"/tags/{release['tag']} ") == 1
    release["sha"] = fields()["sha"]
    save()
elif "/releases/tags/" in line:
    assert args[1].endswith("/" + release["tag"])
    answer(release)
elif found := re.search(r"/releases/assets/(\d+)", line):
    [asset] = [a for a in release["assets"] if a["id"] == int(found[1])]
    if option("-X") == "DELETE":
        release["assets"].remove(asset)
    else:
        name = fields()["name"]
        if any(a["name"] == name for a in release["assets"]):
            sys.exit("gh: Validation Failed: already_exists (HTTP 422)")
        asset["name"] = name
    save()
else:
    sys.exit(f"stand-in gh: unexpected call: {line}")
'''


@pytest.fixture
def root(tmp_path):
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "gh").write_text(GH)
    (tmp_path / "bin" / "gh").chmod(0o755)
    (tmp_path / "head").write_text(NEW)
    (tmp_path / "bundles").mkdir()
    for name in APP:
        (tmp_path / "bundles" / name).write_text("new")
    return tmp_path


def published(root, names=APP, tag="nightly"):
    """The release an earlier push left."""
    (root / "release.json").write_text(json.dumps({
        "tag": tag, "sha": OLD, "title": "Nightly", "notes": "old notes", "next_id": 100,
        "assets": [{"id": i, "name": name, "state": "uploaded", "content": "old"}
                   for i, name in enumerate(names, 1)]}))


def release(root):
    return json.loads((root / "release.json").read_text())


def bundles(root):
    """What phosh-apps reads: the assets that end in .flatpak."""
    return {a["name"]: a["content"] for a in release(root)["assets"]
            if a["name"].endswith(".flatpak")}


def publish(root, prefix="v", **env):
    (root / "output").write_text("")
    env = {**os.environ, "PATH": f"{root}/bin:{os.environ['PATH']}", "GH_DIR": str(root),
           "GH_REPO": "o/app", "BRANCH": "main", "PREFIX": prefix, "GITHUB_SHA": NEW,
           "GITHUB_SERVER_URL": "https://example.invalid",
           "GITHUB_OUTPUT": str(root / "output"), **env}
    return subprocess.run([str(SCRIPT), "bundles"], cwd=root, env=env,
                          capture_output=True, text=True)


def assert_new(root, result):
    assert result.returncode == 0, result.stdout + result.stderr
    assert (root / "output").read_text() == "published=true\n"
    now = release(root)
    assert {a["name"]: a["content"] for a in now["assets"]} == dict.fromkeys(APP, "new")
    assert now["sha"] == NEW
    assert NEW[:7] in now["notes"]


def assert_old(root, result):
    assert result.returncode != 0
    assert (root / "output").read_text() == ""
    now = release(root)
    assert bundles(root) == dict.fromkeys(APP, "old")
    assert (now["sha"], now["notes"]) == (OLD, "old notes")


def test_replaces_the_bundles(root):
    published(root)
    assert_new(root, publish(root))


def test_failed_upload_leaves_the_nightly_as_it_was(root):
    published(root)
    assert_old(root, publish(root, GH_FAIL="^release upload"))
    # The next run also clears what the failed one left.
    assert_new(root, publish(root))


def test_partly_received_upload_leaves_the_nightly_as_it_was(root):
    published(root)
    result = publish(root, GH_TRUNCATE="1")
    assert_old(root, result)
    assert "::error::" in result.stdout


def test_unknown_assets_leave_the_nightly_as_it_was(root):
    published(root)
    assert_old(root, publish(root, GH_FAIL="/releases/tags/"))


@pytest.mark.parametrize("call", ["-X DELETE", "-X PATCH .*/assets/", "git/refs/tags",
                                  "^release edit"])
def test_failure_after_the_upload_is_repaired_by_another_run(root, call):
    published(root)
    result = publish(root, GH_FAIL=call)
    assert result.returncode != 0
    assert (root / "output").read_text() == ""
    assert_new(root, publish(root))


def test_tag_and_notes_change_last(root):
    published(root)
    publish(root)
    writes = [line for line in (root / "log").read_text().splitlines()
              if re.search("upload|edit|PATCH|DELETE", line)]
    assert writes[0].startswith("release upload")
    assert "git/refs/tags/nightly" in writes[-2]
    assert writes[-1].startswith("release edit")


def test_drops_bundles_and_leftovers_the_build_does_not_make(root):
    published(root, [*APP, "a.Old.Devel-x86_64.flatpak", "a.Old.Devel-x86_64.flatpak.next"])
    assert_new(root, publish(root))


def test_first_nightly_creates_the_release(root):
    assert_new(root, publish(root))
    assert release(root)["title"] == "Nightly"


@pytest.mark.parametrize("exists", [True, False])
def test_one_app_of_several_has_its_own_release(root, exists):
    if exists:
        published(root, tag="emptio-nightly")
    assert_new(root, publish(root, "emptio-v"))
    assert release(root)["tag"] == "emptio-nightly"
    if not exists:
        assert release(root)["title"] == "Nightly (emptio)"


def test_older_push_publishes_nothing(root):
    published(root)
    (root / "head").write_text("c" * 40)
    result = publish(root)
    assert result.returncode == 0, result.stderr
    assert (root / "output").read_text() == "published=false\n"
    assert bundles(root) == dict.fromkeys(APP, "old")


def test_no_bundles_publish_nothing(root):
    published(root)
    for path in (root / "bundles").iterdir():
        path.unlink()
    assert_old(root, publish(root))


def test_workflow_runs_the_script_of_its_own_commit():
    text = (ROOT / ".github/workflows/flatpak.yml").read_text()
    job = text[text.index("\n  nightly:\n    name:"):text.index("\n  notify:")]
    assert "ref: ${{ inputs.toolkit-ref || job.workflow_sha }}" in job
    assert "run: .phosh-toolkit/scripts/publish-nightly.sh bundles\n" in job
