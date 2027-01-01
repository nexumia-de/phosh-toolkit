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

    def check(*contexts, edit=lambda ruleset: None):
        ruleset = json.loads(TEMPLATE)
        ruleset["rules"][-1]["parameters"]["required_status_checks"] = [
            {"context": c, "integration_id": 15368} for c in contexts
        ]
        edit(ruleset)
        (tmp_path / ".github/rulesets/main.json").write_text(json.dumps(ruleset))
        return subprocess.run(
            ["/usr/bin/env", "python3", str(ROOT / "scripts/check-ruleset.py"), str(tmp_path)],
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


def test_the_toolkits_own_ruleset_passes():
    assert subprocess.run([str(ROOT / "scripts/check-ruleset.py"), str(ROOT)]).returncode == 0
