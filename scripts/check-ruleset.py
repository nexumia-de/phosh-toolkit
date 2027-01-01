#!/usr/bin/env python3
"""Check a repository's .github/rulesets/main.json (docs/branch-protection.md).

Usage: check-ruleset.py [--not-strict] [--live FILE] [REPOSITORY]
    REPOSITORY    default: the current directory
    --not-strict  the repository does not require up-to-date branches on
                  purpose (say why in its docs)
    --live FILE   also compare with the ruleset GitHub holds. FILE is the
                  saved output of
                  gh api repos/<owner>/<repo>/rulesets/<id>
                  (the id: gh api repos/<owner>/<repo>/rulesets; where that
                  prints [], save that)

The protection is compared with the toolkit's own ruleset, the template:
its rules, no review required, strict status checks from GitHub Actions.
The required checks are compared with the repository's calls of the
reusable workflows. Bypass actors are only reported: the owner decides.

The file is what the owner imports; only --live shows whether GitHub's
ruleset matches it. No network is used. Exit status 1 if something is
wrong.
"""

import argparse
import json
import re
import sys
from pathlib import Path

RULESET = ".github/rulesets/main.json"
TEMPLATE = Path(__file__).resolve().parent.parent / RULESET
# Reusable workflow -> the job of it that a ruleset requires.
REQUIRED = {"flatpak.yml": "Flatpak OK", "release.yml": "Changelog"}
# Reusable workflow -> every check name its jobs report.
REPORTED = {
    "flatpak.yml": r"Flatpak OK|Precheck|REUSE compliance|Flathub linter|Release bundles"
    r"|Publish nightly|Notify the publish repository|Build( nightly)? \(.*\)",
    "release.yml": r"Changelog|Release pull request|Tag release",
}
# Jobs of the Flatpak workflow that rulesets listed before "Flatpak OK".
OUTDATED = re.compile(r" / (REUSE compliance|Build \(.*\))$")
CALL = re.compile(
    r"(?m)^    uses:[ \t]*(?:nexumia-de/phosh-toolkit/|\./)\.github/workflows/([\w.-]+)"
)


def rules(ruleset):
    return {r["type"]: r.get("parameters", {}) for r in ruleset.get("rules", [])}


def required(ruleset):
    status = rules(ruleset).get("required_status_checks", {})
    return status.get("required_status_checks", [])


def workflows(repository):
    """(trigger section, [(job id, job body)]) of every workflow, without comments."""
    for path in sorted(repository.glob(".github/workflows/*.y*ml")):
        text = re.sub(r"(?m)(^|[ \t])#.*$", "", path.read_text())
        head, _, jobs = text.partition("\njobs:")
        trigger = re.search(r"(?ms)^[\"']?on[\"']?:.*?(?=^[\w\"']|\Z)", head)
        # Split at the job ids, the keys indented by two spaces.
        parts = re.split(r"(?m)^  ([\w-]+):[ \t]*$", jobs)
        yield (trigger[0] if trigger else ""), list(zip(parts[1::2], parts[2::2]))


def job_name(job, body):
    name = re.search(r"(?m)^    name:[ \t]*(.+?)[ \t]*$", body)
    return name[1].strip("\"'") if name else job


def on_every_pull_request(trigger):
    """A path filter leaves the checks of many pull requests unreported."""
    if not re.search(r"\bpull_request\b", trigger):
        return False
    block = re.search(r"(?m)^( +)pull_request:.*\n((?:\1 +.*\n?|[ \t]*\n)*)", trigger)
    return not (block and re.search(r"\bpaths(-ignore)?:", block[2]))


def expected_checks(repository):
    """The check names the calls of the reusable workflows report on pull requests."""
    found = []
    for trigger, jobs in workflows(repository):
        if not on_every_pull_request(trigger):
            continue
        for job, body in jobs:
            call = CALL.search(body)
            # A call skipped because of another job (the self-test's "app")
            # reports no check of the jobs inside it. Other conditions are
            # no reason to leave the check out.
            condition = re.search(r"(?m)^    if:(.*(?:\n {5,}.*)*)", body)
            if call and call[1] in REQUIRED and not (condition and "needs." in condition[1]):
                found.append(f"{job_name(job, body)} / {REQUIRED[call[1]]}")
    return found


def reported(context, repository):
    """Whether a job of the repository's workflows can report this check."""
    for _, jobs in workflows(repository):
        for job, body in jobs:
            name = job_name(job, body)
            # An expression in a name can be anything.
            pattern = ".*".join(map(re.escape, re.split(r"\$\{\{.*?\}\}", name)))
            call = CALL.search(body)
            if call:
                pattern += f" / ({REPORTED.get(call[1], '.*')})"
            elif re.search(r"(?m)^    uses:", body):
                pattern += " / .*"
            elif re.search(r"(?m)^      matrix:", body):
                pattern += r"( \(.*\))?"
            if re.fullmatch(pattern, context):
                return True
    return False


def protection(ruleset, template, strict):
    """What is wrong with a ruleset's rules, required check names aside."""
    errors = []
    for key in ("target", "enforcement"):
        if ruleset.get(key) != template[key]:
            errors.append(f'"{key}" must be "{template[key]}"')
    branches = ruleset.get("conditions", {}).get("ref_name", {})
    if "~DEFAULT_BRANCH" not in branches.get("include", []):
        errors.append('the ruleset does not include "~DEFAULT_BRANCH"')
    if {"~DEFAULT_BRANCH", "~ALL"} & set(branches.get("exclude", [])):
        errors.append("the ruleset excludes the default branch")
    have, want = rules(ruleset), rules(template)
    errors += [f'rule "{kind}" is missing' for kind in want if kind not in have]
    reviews = have.get("pull_request", {}).get("required_approving_review_count", 0)
    if reviews:
        errors.append(f"{reviews} approving review(s) required: nothing could be merged")
    status = have.get("required_status_checks")
    if status is not None and strict and not status.get("strict_required_status_checks_policy"):
        errors.append("status checks are not strict (branch up to date)")
    actions = want["required_status_checks"]["required_status_checks"][0]["integration_id"]
    errors += [
        f'check "{c["context"]}" is not bound to GitHub Actions (integration_id {actions})'
        for c in required(ruleset)
        if c.get("integration_id") != actions
    ]
    return errors


def file_problems(repository, template, strict):
    path = repository / RULESET
    if not path.is_file():
        return [f"{RULESET} is missing"], None
    ruleset = json.loads(path.read_text())
    errors = protection(ruleset, template, strict)
    if "required_status_checks" in rules(ruleset):
        contexts = [c["context"] for c in required(ruleset)]
        errors += [
            f'check "{c}" is outdated: require "{c.split(" / ")[0]} / Flatpak OK"'
            for c in contexts
            if OUTDATED.search(c)
        ]
        errors += [
            f'check "{c}" is not required' for c in expected_checks(repository) if c not in contexts
        ]
    return errors, ruleset


def live_problems(repository, path, ruleset, template, strict):
    live = json.loads(Path(path).read_text())
    if live == []:
        return ["GitHub has no ruleset: the branch is not protected"]
    if not isinstance(live, dict) or "rules" not in live:
        return [f"{path} is not one ruleset: save gh api repos/<owner>/<repo>/rulesets/<id>"]
    errors = protection(live, template, strict)
    contexts = [c["context"] for c in required(live)]
    errors += [
        f'check "{c}" is required, but no job of the workflows reports it'
        for c in contexts
        if not reported(c, repository)
    ]
    if ruleset is not None:
        for key in ("include", "exclude"):
            ours, theirs = (
                sorted(r.get("conditions", {}).get("ref_name", {}).get(key, []))
                for r in (ruleset, live)
            )
            if ours != theirs:
                errors.append(f"branch {key} is {theirs}, in the file {ours}")
        errors += [f'rule "{k}" of the file is missing' for k in rules(ruleset) if k not in rules(live)]
        errors += [f'rule "{k}" is not in the file' for k in rules(live) if k not in rules(ruleset)]
        wanted = [c["context"] for c in required(ruleset)]
        errors += [f'check "{c}" of the file is not required' for c in wanted if c not in contexts]
        errors += [f'check "{c}" is required but not in the file' for c in contexts if c not in wanted]
    return errors


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("repository", nargs="?", default=".", type=Path)
    parser.add_argument("--not-strict", action="store_true")
    parser.add_argument("--live", metavar="FILE")
    args = parser.parse_args(argv)
    template = json.loads(TEMPLATE.read_text())
    errors, ruleset = file_problems(args.repository, template, not args.not_strict)
    for actor in (ruleset or {}).get("bypass_actors", []):
        print(
            f"check-ruleset: note: {actor.get('actor_type')} {actor.get('actor_id')} may bypass "
            f"({actor.get('bypass_mode')}) (docs/branch-protection.md, Bypass)"
        )
    for error in errors:
        print(f"::error file={RULESET}::{error}")
    if args.live:
        live = live_problems(args.repository, args.live, ruleset, template, not args.not_strict)
        for error in live:
            print(f"::error::on GitHub: {error}")
        errors += live
    if not errors:
        print("check-ruleset: passed.")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
