#!/usr/bin/env python3
"""Check a repository's .github/rulesets/main.json (docs/branch-protection.md).

Usage: check-ruleset.py [REPOSITORY]        default: the current directory

The protection is compared with the toolkit's own ruleset, the template:
its rules, no review required, strict status checks from GitHub Actions.
The required checks are compared with the repository's calls of the
reusable workflows. Bypass actors are only reported: the owner decides.

The file is what the owner imports; whether GitHub's settings match it
cannot be seen from here. Exit status 1 if something is wrong.
"""

import json
import re
import sys
from pathlib import Path

RULESET = ".github/rulesets/main.json"
TEMPLATE = Path(__file__).resolve().parent.parent / RULESET
# Reusable workflow -> the job of it that a ruleset requires.
REQUIRED = {"flatpak.yml": "Flatpak OK", "release.yml": "Changelog"}
# Jobs of the Flatpak workflow that rulesets listed before "Flatpak OK".
OUTDATED = re.compile(r" / (REUSE compliance|Build \(.*\))$")


def rules(ruleset):
    return {r["type"]: r.get("parameters", {}) for r in ruleset.get("rules", [])}


def expected_checks(repository):
    """The check names the calls of the reusable workflows report on pull requests."""
    found = []
    for path in sorted(repository.glob(".github/workflows/*.y*ml")):
        text = path.read_text()
        if not re.search(r"\bpull_request\b", text.split("\njobs:")[0]):
            continue
        # Split at the job ids, the keys indented by two spaces.
        parts = re.split(r"(?m)^  ([\w-]+):[ \t]*(?:#.*)?$", text.partition("\njobs:")[2])
        for job, body in zip(parts[1::2], parts[2::2]):
            call = re.search(
                r"(?m)^    uses:[ \t]*nexumia-de/phosh-toolkit/\.github/workflows/([\w.-]+)@", body
            )
            if call and call[1] in REQUIRED:
                name = re.search(r"(?m)^    name:[ \t]*(.+?)[ \t]*$", body)
                name = name[1].strip("\"'") if name else job
                found.append(f"{name} / {REQUIRED[call[1]]}")
    return found


def problems(repository):
    path = repository / RULESET
    if not path.is_file():
        return [f"{RULESET} is missing"], []
    ruleset = json.loads(path.read_text())
    template = json.loads(TEMPLATE.read_text())
    errors = []
    for key in ("target", "enforcement"):
        if ruleset.get(key) != template[key]:
            errors.append(f'"{key}" must be "{template[key]}"')
    if "~DEFAULT_BRANCH" not in ruleset.get("conditions", {}).get("ref_name", {}).get("include", []):
        errors.append('the ruleset does not include "~DEFAULT_BRANCH"')
    have, want = rules(ruleset), rules(template)
    errors += [f'rule "{kind}" is missing' for kind in want if kind not in have]
    reviews = have.get("pull_request", {}).get("required_approving_review_count", 0)
    if reviews:
        errors.append(f"{reviews} approving review(s) required: nothing could be merged")
    status = have.get("required_status_checks")
    if status is not None:
        if not status.get("strict_required_status_checks_policy"):
            errors.append("status checks are not strict (branch up to date)")
        checks = status.get("required_status_checks", [])
        actions = want["required_status_checks"]["required_status_checks"][0]["integration_id"]
        contexts = [c["context"] for c in checks]
        errors += [
            f'check "{c["context"]}" is not bound to GitHub Actions (integration_id {actions})'
            for c in checks
            if c.get("integration_id") != actions
        ]
        errors += [
            f'check "{c}" is outdated: require "{c.split(" / ")[0]} / Flatpak OK"'
            for c in contexts
            if OUTDATED.search(c)
        ]
        errors += [
            f'check "{c}" is not required' for c in expected_checks(repository) if c not in contexts
        ]
    notes = [
        f'{a.get("actor_type")} {a.get("actor_id")} may bypass ({a.get("bypass_mode")})'
        for a in ruleset.get("bypass_actors", [])
    ]
    return errors, notes


def main(argv):
    errors, notes = problems(Path(argv[0] if argv else "."))
    for note in notes:
        print(f"check-ruleset: note: {note} (docs/branch-protection.md, Bypass)")
    for error in errors:
        print(f"::error file={RULESET}::{error}")
    if not errors:
        print("check-ruleset: passed.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
