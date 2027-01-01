---
type: Playbook
title: Branch protection
description: How main and the release tags are protected with GitHub rulesets imported from .github/rulesets/main.json and tags.json.
tags: [github, rulesets, ci, branches, releases]
generated: { by: claude-code/2.1.310, at: 2026-10-25T12:10:00Z }
sources:
  - id: rulesets
    resource: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/managing-rulesets-for-a-repository
    title: GitHub Docs, managing rulesets for a repository
  - id: rules
    resource: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/available-rules-for-rulesets
    title: GitHub Docs, available rules for rulesets
---

# Goal

`main` changes only through pull requests whose CI is green. Agents
open those pull requests after each task (see `agents/core.md`, "After the
task").

# The ruleset file

Every repository carries `.github/rulesets/main.json`, a ruleset in
GitHub's import format.[^rulesets] It targets the default branch and
contains:

* **Restrict deletions** and **block force pushes**.
* **Require a pull request**, with **0 required approvals**: GitHub does
  not let the owner approve their own pull requests, and pull requests
  opened by agents run under the owner's account. With 1 approval
  required nothing could ever be merged.
* **Require status checks**, strict (branch up to date), each check
  bound to GitHub Actions (`integration_id` 15368). The names are the
  check names as GitHub shows them on a pull request: a job called
  through a reusable workflow is `<caller job> / <job name>`.[^rules]
  Of the reusable Flatpak workflow only its last job is required,
  `flatpak / Flatpak OK`: it fails when any other job of the workflow
  failed or was cancelled and passes when they passed or were skipped
  ([Flatpak workflow](flatpak-workflow.md#precheck-and-flatpak-ok)).
* **Bypass**: repository admins (`RepositoryRole` 5), for emergencies
  (see [Bypass](#bypass)).

| Repository | Required checks |
|---|---|
| phosh-toolkit | `validate`, `lib`, `flatpak / Flatpak OK` |
| an app | its own test job (e.g. `test`), `flatpak / Flatpak OK`, `release / Changelog` if it uses the release workflow |
| phosh-apps | `build` (job of *Publish*; on pull requests it signs with a throwaway key and never deploys) |

Rulesets written before 2026-11-22 list `flatpak / REUSE compliance`,
`flatpak / Build (x86_64)` and `flatpak / Build (aarch64)` instead.
Those jobs keep their names, so such a ruleset goes on working; each
app switches to `flatpak / Flatpak OK` in its own pull request, after
which the owner imports the file again.

# Release tags

`.github/rulesets/tags.json` of this repository protects the tags `v*`
and `*-v*` (Domus: `emptio-v0.1.0`) in every repository that releases:
once made, a tag cannot be moved or deleted, so a version always names
the same commit. The nightly tags (`nightly`, `emptio-nightly`) do not
match; every push moves them. The file is the same for all repositories,
so they hold no copy of it.

- **Making a tag is not restricted.** The release workflows and the firm
  make the tags; `tag-release.yml` does it with `GITHUB_TOKEN`, which
  such a rule would refuse, and an admin's token could pass it anyway.
  What keeps a tag on unreviewed code from being released is the check in
  the Flatpak workflow
  ([release channels](flatpak-workflow.md#release-channels)).
- **No bypass**: agents act under an admin account ([bypass](#bypass)),
  so one for admins would leave little of the rule. To remove a wrong tag all the same, the owner sets the ruleset to
  *Disabled* for a moment. Normally a bad release is followed by a higher
  version ([rollback](rollback.md)).

Agents cannot import it ([applying it](#applying-it)). Importing the file
was not tried from here; its fields follow GitHub's REST description of
rulesets, read on 2027-01-01.

# Checking the file

`scripts/check-ruleset.py` compares a repository's ruleset file with
this repository's: the same rules, no review required, strict checks
from GitHub Actions, `… / Flatpak OK` and `… / Changelog` for every job
that calls those workflows on every pull request (not where a path filter
limits the workflow, or the job's `if:` depends on another job through
`needs.`), and none of the old job names. `examples/check.sh`
runs it; an app gets it with `scripts/check.sh` once it copies those
lines and pins a toolkit tag that has the script. A repository that does
not require up-to-date branches on purpose passes `--not-strict` in its
own `check.sh` and says why in its docs (nuntius, a fork whose upstream
merges a strict rule would block).

## Against GitHub's ruleset

The file is only what gets imported. Agents in a cloud session can read
(not change) what GitHub holds:

```sh
gh api repos/nexumia-de/<repository>/rulesets
```

```sh
gh api repos/nexumia-de/<repository>/rulesets/<id> > ruleset-live.json
```

```sh
../phosh-toolkit/scripts/check-ruleset.py --live ruleset-live.json
```

`--live` checks in GitHub's ruleset: target, enforcement `active`, the
default branch included and not excluded, the template's rules, no
required review, strict checks (unless `--not-strict`), checks bound to
GitHub Actions, and required checks that no job produces. Against the
file it compares the included and excluded branches, the rule types
(missing and extra) and the required check names. Not compared: the
ruleset's name, the other parameters of the pull request rule (such as
the merge methods), bypass actors, and any further ruleset of the
repository. Where the first command prints `[]`, there is no
ruleset; save that output and the script says so. Bypass actors are only
returned to admins.

Read on 2027-01-01: phosh-toolkit's ruleset on GitHub still requires the
old job names and neither `lib` nor `flatpak / Flatpak OK`; phosh-apps'
is not strict although the file is; nuntius has none (`phosh` is
unprotected); domus matches.

# Bypass

State on 2027-01-01: the toolkit's ruleset, and so the files copied from
it, lets repository admins bypass every rule, always. The owner's
account is admin, and agents that act under it (the firm included) have
the same right; `agents/core.md` forbids using it, but nothing enforces
that.

Recommendation, **for the owner to decide**: no bypass on the default
branch. In an emergency the owner can still switch the ruleset to
*Disabled* for a moment. Before removing it, make sure nothing pushes to
the default branch directly. Until the owner decides, the files stay as
they are, and the check only reports the bypass.

# Applying it

Agents in the cloud environment can read the rulesets but not change
them, so the owner imports the file once per repository:

1. Settings → Rules → Rulesets → **New ruleset → Import a ruleset**,
   choose `.github/rulesets/main.json` (download it from the repository
   first).
2. Delete any older hand-made ruleset for `main`; rules of several
   rulesets add up, so an old one does no harm but is confusing.

The release tags need a second ruleset, in every repository that
releases: download `.github/rulesets/tags.json` from **this** repository
once and import it in each of them in the same way.

To **re-import** after the file changed (the steps were not tried from
here, and GitHub's labels may differ):

1. Merge the change, then download `.github/rulesets/main.json` from the
   default branch (open the file → *Download raw file*).
2. Repository → *Settings* → *Rules* → *Rulesets* → open *protect main*
   → *…* → *Delete ruleset*. An import does not update a ruleset, and
   old required checks would stay next to the new ones.
3. *New ruleset* → *Import a ruleset* → choose the file → *Create*. Do
   this right after step 2: in between, `main` is not protected.
4. Open an open pull request and see that the checks marked *Required*
   are those of the file and all report.

Adding checks by hand in the ruleset editor is error-prone: "Add checks"
only suggests checks that ran recently, and a name typed without the
`flatpak / ` prefix never matches, so the merge button stays blocked.

# Keeping it in sync

Jobs inside the reusable Flatpak workflow can be added or renamed
without touching any ruleset, as long as `Flatpak OK` keeps its name.
Renaming a repository's own job (`test`, `validate`) or the calling job
(`flatpak:`) still changes a required check name: update
`.github/rulesets/main.json` in the same pull request and re-import it,
otherwise every later pull request waits for a check that no longer
exists. A new app repository copies an app's file and adjusts its own
test job name.
