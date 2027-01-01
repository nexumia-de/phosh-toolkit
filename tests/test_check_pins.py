"""scripts/check_pins.py: the places an app pins the toolkit in."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import check_pins  # noqa: E402

ONE = "1" * 40
TWO = "2" * 40

MANIFEST = """\
id: de.nexumia.Test
modules:
  - name: other
    sources:
      - type: git
        commit: {other}
  - name: phosh-toolkit
    buildsystem: simple
    sources:
      - type: git
        url: https://github.com/nexumia-de/phosh-toolkit.git
        tag: v0.26.2
        commit: {commit}
  - name: app
    sources:
      - type: dir
        path: .
"""
WORKFLOW = """\
jobs:
  flatpak:
    uses: nexumia-de/phosh-toolkit/.github/workflows/flatpak.yml@{commit} # v0.26.2
  other:
    steps:
      - uses: actions/checkout@{other} # v7
"""
PRE_COMMIT = """\
repos:
  - repo: https://github.com/nexumia-de/phosh-toolkit
    # The commit of the toolkit tag the app's workflows pin.
    rev: {commit}  # frozen: v0.26.2
    hooks:
      - id: phosh-metadata
  - repo: https://github.com/fsfe/reuse-tool
    rev: {other}
"""
OTHER = "f" * 40


def app(root, workflow=ONE, manifest=ONE, pre_commit=None):
    (root / ".github" / "workflows").mkdir(parents=True)
    (root / ".github" / "workflows" / "flatpak.yml").write_text(
        WORKFLOW.format(commit=workflow, other=OTHER))
    (root / "de.nexumia.Test.yml").write_text(
        MANIFEST.format(commit=manifest, other=OTHER))
    if pre_commit:
        (root / ".pre-commit-config.yaml").write_text(
            PRE_COMMIT.format(commit=pre_commit, other=OTHER))


def test_finds_each_place_and_no_other_pin(tmp_path):
    app(tmp_path, pre_commit=ONE)
    found = check_pins.pins(tmp_path, [tmp_path / "de.nexumia.Test.yml"])
    assert found == {
        ".github/workflows/flatpak.yml:3": ONE,
        "de.nexumia.Test.yml (module phosh-toolkit)": ONE,
        ".pre-commit-config.yaml": ONE,
    }


def test_same_commit_everywhere_says_so(tmp_path, capsys):
    app(tmp_path)
    assert check_pins.main(["--root", str(tmp_path)]) == 0
    assert "all at the same ref" in capsys.readouterr().out


def test_a_difference_only_warns(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    app(tmp_path, manifest=TWO)
    assert check_pins.main(["--root", str(tmp_path)]) == 0
    error = capsys.readouterr().err
    assert error.startswith("warning:") and ONE[:12] in error and TWO[:12] in error


def test_a_difference_is_an_annotation_in_actions(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    app(tmp_path, pre_commit=TWO)
    assert check_pins.main(["--root", str(tmp_path)]) == 0
    assert capsys.readouterr().out.startswith("::warning::")


def test_strict_fails_on_a_difference(tmp_path, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    app(tmp_path, manifest=TWO)
    assert check_pins.main(["--root", str(tmp_path), "--strict"]) == 1


def test_an_app_without_the_toolkit_passes(tmp_path, capsys):
    assert check_pins.main(["--root", str(tmp_path), "missing.yml"]) == 0
    assert "0 pin(s)" in capsys.readouterr().out


def test_the_submodule_is_read_from_the_index(tmp_path):
    app(tmp_path)

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t",
                        "-c", "user.email=t@invalid", *args], check=True,
                       capture_output=True)
    git("init", "-q")
    (tmp_path / ".gitmodules").write_text(
        '[submodule "toolkit"]\n\tpath = toolkit\n'
        "\turl = https://github.com/nexumia-de/phosh-toolkit.git\n"
        '[submodule "other"]\n\tpath = other\n'
        "\turl = https://github.com/flathub/shared-modules.git\n")
    git("update-index", "--add", "--cacheinfo", f"160000,{TWO},toolkit")
    git("update-index", "--add", "--cacheinfo", f"160000,{OTHER},other")
    git("add", ".gitmodules")
    git("commit", "-q", "-m", "submodules")
    assert check_pins.submodules(tmp_path) == {"submodule toolkit": TWO}
    # Moved and staged, not committed yet: what the next commit will have.
    git("update-index", "--cacheinfo", f"160000,{ONE},toolkit")
    assert check_pins.submodules(tmp_path) == {"submodule toolkit": ONE}


def test_two_refs_in_one_workflow_file_are_both_compared(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    app(tmp_path)
    path = tmp_path / ".github" / "workflows" / "flatpak.yml"
    path.write_text(path.read_text() + (
        "  release:\n"
        f"    uses: nexumia-de/phosh-toolkit/.github/workflows/release.yml@{TWO} # v0.27.0\n"))
    found = check_pins.workflows(tmp_path)
    assert found == {".github/workflows/flatpak.yml:3": ONE,
                     ".github/workflows/flatpak.yml:8": TWO}
    assert check_pins.main(["--root", str(tmp_path), "--strict"]) == 1
    assert check_pins.main(["--root", str(tmp_path)]) == 0
    assert "different refs" in capsys.readouterr().err


def test_a_branch_instead_of_a_commit_is_a_difference(tmp_path, capsys, monkeypatch):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    app(tmp_path)
    path = tmp_path / ".github" / "workflows" / "flatpak.yml"
    path.write_text(path.read_text().replace(f"@{ONE} # v0.26.2", "@main"))
    assert check_pins.workflows(tmp_path) == {
        ".github/workflows/flatpak.yml:3": "main"}
    assert check_pins.main(["--root", str(tmp_path), "--strict"]) == 1
    error = capsys.readouterr().err
    assert "main" in error and ONE[:12] in error


def test_a_branch_everywhere_is_no_difference_in_the_workflows(tmp_path):
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "a.yml").write_text(
        "jobs:\n  a:\n    uses: nexumia-de/phosh-toolkit/.github/workflows/flatpak.yml@main\n"
        "  b:\n    steps:\n"
        "      - uses: 'nexumia-de/phosh-toolkit/.github/actions/apt-install@main'\n")
    assert list(check_pins.workflows(tmp_path).values()) == ["main", "main"]


def test_a_manifest_module_without_commit_gives_its_tag(tmp_path):
    path = tmp_path / "app.yml"
    path.write_text(MANIFEST.format(commit=ONE, other=OTHER).replace(
        f"        commit: {ONE}\n", ""))
    assert check_pins.manifest(path) == "v0.26.2"


CHECKOUT = """\
jobs:
  test:
    steps:
      - uses: actions/checkout@{other} # v7.0.1
        with:
          ref: {other}
      - name: Check out phosh-toolkit
        uses: actions/checkout@{other} # v7.0.1
        with:
{keys}
      - run: echo
        env:
          ref: {other}
"""


@pytest.mark.parametrize("keys, line, ref", [
    (["repository: nexumia-de/phosh-toolkit", f"ref: {ONE} # v0.27.0",
      "path: toolkit"], 11, ONE),
    ([f"ref: '{ONE}'", "", "# the toolkit", "path: toolkit",
      'repository: "nexumia-de/phosh-toolkit"  # ours'], 10, ONE),
    (["repository: nexumia-de/phosh-toolkit", "path: toolkit"],
     10, "(default)"),
    (["repository: nexumia-de/phosh-toolkit",
      "ref: ${{ steps.pin.outputs.commit }}"], None, None),
    (["repository: nexumia-de/phosh-toolkit-other", f"ref: {ONE}"],
     None, None),
])
def test_the_ref_of_a_checkout_step(tmp_path, keys, line, ref):
    """Ludus checks the toolkit out with actions/checkout."""
    folder = tmp_path / ".github" / "workflows"
    folder.mkdir(parents=True)
    (folder / "test.yml").write_text(CHECKOUT.format(
        other=OTHER, keys="\n".join(key and " " * 10 + key for key in keys)))
    assert check_pins.workflows(tmp_path) == (
        {f".github/workflows/test.yml:{line}": ref} if line else {})


def test_a_comment_after_the_module_name(tmp_path):
    path = tmp_path / "app.yml"
    path.write_text(MANIFEST.format(commit=ONE, other=OTHER).replace(
        "name: phosh-toolkit", "name: phosh-toolkit  # shared package"))
    assert check_pins.manifest(path) == ONE


@pytest.mark.parametrize("url", [
    "'https://github.com/nexumia-de/phosh-toolkit'",
    '"https://github.com/nexumia-de/phosh-toolkit.git"',
    "https://github.com/nexumia-de/phosh-toolkit  # the hooks"])
def test_a_quoted_or_commented_hook_repository(tmp_path, url):
    (tmp_path / ".pre-commit-config.yaml").write_text(
        PRE_COMMIT.format(commit=ONE, other=OTHER).replace(
            "https://github.com/nexumia-de/phosh-toolkit", url))
    assert check_pins.pre_commit(tmp_path) == ONE
