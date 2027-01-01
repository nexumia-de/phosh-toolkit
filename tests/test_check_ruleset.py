"""scripts/check-ruleset.py against repositories made of fixtures."""

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
TEMPLATE = (ROOT / ".github/rulesets/main.json").read_text()
WORKFLOW = """name: {name}
on:
  pull_request:
jobs:
  {job}:
    uses: nexumia-de/phosh-toolkit/.github/workflows/{name}@{sha} # v0.28.0
"""


@pytest.fixture
def check(tmp_path):
    """An app that calls both workflows; check() takes the required checks."""
    workflows = tmp_path / ".github/workflows"
    workflows.mkdir(parents=True)
    for job, name in (("flatpak", "flatpak.yml"), ("release", "release.yml")):
        (workflows / name).write_text(WORKFLOW.format(job=job, name=name, sha="a" * 40))
    (tmp_path / ".github/rulesets").mkdir()

    def check(*contexts, edit=lambda ruleset: None, args=()):
        ruleset = json.loads(TEMPLATE)
        ruleset["rules"][-1]["parameters"]["required_status_checks"] = [
            {"context": c, "integration_id": 15368} for c in contexts
        ]
        edit(ruleset)
        (tmp_path / ".github/rulesets/main.json").write_text(json.dumps(ruleset))
        return subprocess.run(
            [str(ROOT / "scripts/check-ruleset.py"), *args, str(tmp_path)],
            capture_output=True,
            text=True,
        )

    return check


GOOD = ("test", "flatpak / Flatpak OK", "release / Changelog")


def test_current_ruleset_passes_and_reports_the_bypass(check):
    result = check(*GOOD)
    assert result.returncode == 0, result.stdout
    assert "may bypass (always)" in result.stdout


def test_outdated_checks_fail(check):
    result = check("test", "flatpak / REUSE compliance", "flatpak / Build (x86_64)",
                   "release / Changelog")
    assert result.returncode == 1
    assert result.stdout.count("is outdated") == 2
    assert '"flatpak / Flatpak OK" is not required' in result.stdout


def test_missing_changelog_fails(check):
    assert '"release / Changelog" is not required' in check(*GOOD[:2]).stdout


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r.update(enforcement="disabled"),
        lambda r: r["rules"].pop(0),
        lambda r: r["rules"][-1]["parameters"].update(strict_required_status_checks_policy=False),
        lambda r: r["rules"][2]["parameters"].update(required_approving_review_count=1),
        lambda r: r["rules"][-1]["parameters"]["required_status_checks"][0].pop("integration_id"),
        lambda r: r["conditions"]["ref_name"].update(include=["refs/heads/x"]),
    ],
)
def test_weaker_protection_fails(check, edit):
    assert check(*GOOD, edit=edit).returncode == 1


def test_missing_file_fails(tmp_path):
    result = subprocess.run(
        [str(ROOT / "scripts/check-ruleset.py"), str(tmp_path)], capture_output=True, text=True
    )
    assert result.returncode == 1
    assert "is missing" in result.stdout


def not_strict(ruleset):
    ruleset["rules"][-1]["parameters"]["strict_required_status_checks_policy"] = False


def test_not_strict_can_be_declared(check):
    assert check(*GOOD, edit=not_strict).returncode == 1
    assert check(*GOOD, edit=not_strict, args=["--not-strict"]).returncode == 0


@pytest.mark.parametrize(
    "trigger",
    [
        "on:\n  pull_request:\n    paths: [linux/**]\n",
        "on:\n  pull_request:\n    branches: [main]\n\n    paths-ignore:\n      - docs/**\n",
        "# pull_request builds are elsewhere\non:\n  push:\n    tags: ['v*']  # no pull_request\n",
    ],
)
def test_workflows_not_on_every_pull_request_are_not_demanded(check, tmp_path, trigger):
    path = tmp_path / ".github/workflows/flatpak.yml"
    path.write_text(trigger + "jobs:" + path.read_text().split("\njobs:")[1])
    result = check("test", "release / Changelog")
    assert result.returncode == 0, result.stdout


def test_a_path_filter_on_push_still_demands_the_check(check, tmp_path):
    path = tmp_path / ".github/workflows/flatpak.yml"
    path.write_text(path.read_text().replace("on:\n", "on:\n  push:\n    paths: [a]\n"))
    assert '"flatpak / Flatpak OK" is not required' in check("release / Changelog").stdout


def conditional(tmp_path, condition):
    path = tmp_path / ".github/workflows/flatpak.yml"
    path.write_text(path.read_text().replace("    uses:", f"    if: {condition}\n    uses:"))


@pytest.mark.parametrize(
    "condition",
    ["needs.changes.outputs.workflow == 'true'", ">-\n      github.actor != 'x' &&\n      needs.a.result == 'success'"],
)
def test_a_call_that_depends_on_another_job_is_not_demanded(check, tmp_path, condition):
    conditional(tmp_path, condition)
    assert check("release / Changelog").returncode == 0


def test_another_condition_does_not_hide_a_required_check(check, tmp_path):
    """domus: one call per app, each with an "if:" on the chosen app."""
    (tmp_path / ".github/workflows/flatpak.yml").unlink()
    call = """  {0}:
    if: github.event_name != 'workflow_dispatch' || inputs.app == '{0}'
    uses: nexumia-de/phosh-toolkit/.github/workflows/release.yml@{1}
"""
    apps = ["emptio", "mixtura", "culina"]
    (tmp_path / ".github/workflows/release.yml").write_text(
        "on:\n  pull_request:\njobs:\n" + "".join(call.format(a, "a" * 40) for a in apps)
    )
    assert check(*[f"{a} / Changelog" for a in apps]).returncode == 0
    result = check("CI OK")
    assert result.returncode == 1
    assert result.stdout.count("/ Changelog\" is not required") == 3


@pytest.fixture
def live(check, tmp_path):
    """check() with the file holding GOOD and GitHub holding what is given."""
    (tmp_path / ".github/workflows/tests.yml").write_text(
        "on: [pull_request]\njobs:\n  test:\n    runs-on: x\n"
    )

    def live(content):
        (tmp_path / "live.json").write_text(json.dumps(content))
        return check(*GOOD, args=["--live", str(tmp_path / "live.json")])

    return live


def github(*contexts):
    ruleset = json.loads(TEMPLATE)
    ruleset["rules"][-1]["parameters"]["required_status_checks"] = [
        {"context": c, "integration_id": 15368} for c in contexts
    ]
    return {"id": 1, "current_user_can_bypass": "never", **ruleset}


def test_live_ruleset_equal_to_the_file_passes(live):
    result = live(github(*GOOD))
    assert result.returncode == 0, result.stdout


def test_live_ruleset_with_old_names_differs(live):
    out = live(github("test", "flatpak / Build (x86_64)", "release / Changelog")).stdout
    assert '"flatpak / Flatpak OK" of the file is not required' in out
    assert '"flatpak / Build (x86_64)" is required but not in the file' in out
    assert "no job" not in out


@pytest.mark.parametrize("context", ["tests", "flatpak / Flatpack OK", "publish / Changelog"])
def test_live_check_no_job_reports(live, context):
    result = live(github(*GOOD, context))
    assert result.returncode == 1
    assert f'"{context}" is required, but no job' in result.stdout


@pytest.mark.parametrize(
    "edit, message",
    [
        (lambda r: r["conditions"]["ref_name"].update(exclude=["~DEFAULT_BRANCH"]), "excludes the default"),
        (lambda r: r["conditions"]["ref_name"].update(exclude=["refs/heads/main"]), "branch exclude is"),
        (lambda r: r["conditions"]["ref_name"].update(include=["~DEFAULT_BRANCH", "refs/heads/x"]), "branch include is"),
        (lambda r: r.update(enforcement="evaluate"), '"enforcement" must be "active"'),
        (lambda r: r.update(enforcement="disabled"), '"enforcement" must be "active"'),
        (lambda r: r["rules"].pop(0), 'rule "deletion" of the file is missing'),
        (lambda r: r["rules"].append({"type": "update"}), 'rule "update" is not in the file'),
    ],
)
def test_live_ruleset_differences(live, edit, message):
    ruleset = github(*GOOD)
    edit(ruleset)
    result = live(ruleset)
    assert result.returncode == 1
    assert message in result.stdout


def test_no_live_ruleset_and_a_list_are_reported(live):
    assert "not protected" in live([]).stdout
    assert "not one ruleset" in live([{"id": 1}]).stdout


def test_the_toolkits_own_ruleset_fits_its_workflows():
    """Its file, read as GitHub's answer: every check is reported by a job."""
    path = ROOT / ".github/rulesets/main.json"
    result = subprocess.run(
        [str(ROOT / "scripts/check-ruleset.py"), "--live", str(path), str(ROOT)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout
    assert {c["context"] for c in json.loads(TEMPLATE)["rules"][-1]["parameters"][
        "required_status_checks"]} == {"validate", "lib", "flatpak / Flatpak OK"}
