"""scripts/check-pin.sh with the job context values of a caller."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SHA = "a" * 40
FLATPAK = "nexumia-de/phosh-toolkit/.github/workflows/flatpak.yml"


def check(ref, toolkit_ref="", caller="nexumia-de/app", **values):
    return subprocess.run(
        ["bash", str(ROOT / "scripts/check-pin.sh")],
        env={
            **os.environ,
            "GITHUB_REPOSITORY": caller,
            "WORKFLOW_REPOSITORY": "nexumia-de/phosh-toolkit",
            "WORKFLOW_REF": f"{FLATPAK}@{ref}",
            "WORKFLOW_SHA": SHA,
            "TOOLKIT_REF": toolkit_ref,
            **values,
        },
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize("ref, toolkit_ref", [(SHA, ""), ("refs/tags/v0.7.0", ""), (SHA, SHA)])
def test_pinned(ref, toolkit_ref):
    assert check(ref, toolkit_ref).returncode == 0


@pytest.mark.parametrize(
    "ref, toolkit_ref",
    [("refs/heads/main", ""), ("main", ""), ("refs/heads/claude/x", ""),
     (SHA, "v0.6.0"), (SHA, "b" * 40), (SHA, "main")],
)
def test_not_pinned(ref, toolkit_ref):
    result = check(ref, toolkit_ref)
    assert result.returncode == 1
    assert "::error::" in result.stdout


def test_says_pinned_only_for_a_commit_or_a_tag():
    assert "is pinned" in check(SHA).stdout
    other = check("refs/pull/1/merge")
    assert other.returncode == 0
    assert "is pinned" not in other.stdout and "::warning::" in other.stdout


@pytest.mark.parametrize("empty", ["WORKFLOW_REF", "WORKFLOW_SHA", "WORKFLOW_REPOSITORY"])
def test_an_empty_context_value_warns_and_passes(empty):
    result = check("refs/heads/main", "v0.6.0", **{empty: ""})
    assert result.returncode == 0
    assert "::warning::" in result.stdout and "is pinned" not in result.stdout


def test_the_toolkit_itself_is_exempt():
    result = check("refs/heads/main", caller="nexumia-de/phosh-toolkit")
    assert result.returncode == 0


@pytest.mark.parametrize("workflow", ["flatpak.yml", "release.yml"])
def test_the_check_runs_before_the_chosen_scripts(workflow):
    """A stale toolkit-ref may name scripts without this check."""
    text = (ROOT / ".github/workflows" / workflow).read_text()
    own = text.index("ref: ${{ job.workflow_sha }}")
    run = text.index("run: .phosh-toolkit/scripts/check-pin.sh")
    assert own < run < text.index("ref: ${{ inputs.toolkit-ref || job.workflow_sha }}")


@pytest.mark.parametrize("workflow", ["flatpak.yml", "release.yml"])
def test_the_workflow_passes_the_job_context(workflow):
    text = (ROOT / ".github/workflows" / workflow).read_text()
    step = text[text.index("- name: Check the toolkit pin") : text.index("run: .phosh-toolkit/scripts/check-pin.sh")]
    assert [line.strip() for line in step.splitlines()[2:] if line.strip()] == [
        "WORKFLOW_REF: ${{ job.workflow_ref }}",
        "WORKFLOW_SHA: ${{ job.workflow_sha }}",
        "WORKFLOW_REPOSITORY: ${{ job.workflow_repository }}",
        "TOOLKIT_REF: ${{ inputs.toolkit-ref }}",
    ]
