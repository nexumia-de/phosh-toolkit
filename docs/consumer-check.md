---
type: Playbook
title: Consumer check
description: scripts/check-consumers.sh runs the checks of the apps that use the toolkit against a toolkit checkout, before the change is tagged; how it decides, what it skips, the CI job and how to make it required.
tags: [ci, testing, agents, toolkit, apps]
resource: ../scripts/check-consumers.sh
generated: { by: claude-code/2.1.358, at: 2027-01-01T00:00:00Z }
sources:
  - id: run
    resource: ../scripts/check-consumers.sh
    title: scripts/check-consumers.sh, run for all eleven apps in a cloud session on Ubuntu 24.04, 2027-01-01
---

# Why

Every app pins the toolkit to a tag, so a toolkit change meets the apps
only when they adopt that tag: after the merge, one pull request per
app. Until 2027-01-01 nothing tested a change against the apps before
that; reviewers cloned some of them by hand. Most changes come from the
firm's sessions, which need one command that answers "does this break
an app?" the same way for every session and in CI.

# Use

Before the pull request of any change to `lib/phosh_toolkit/`,
`scripts/` or `examples/check.sh`:

```sh
scripts/check-consumers.sh
```

With names it checks only those apps, which is enough while working on a
module few apps use (the [Used by](shared-connection.md#used-by) table
says which):

```sh
scripts/check-consumers.sh cirro mirage
```

One line per app:

| Line | Meaning |
|---|---|
| `consumer owner/repo: passed` | the app's check and the name check pass with this checkout |
| `consumer owner/repo: failed (LOG)` | they pass with the toolkit the app pins and fail with this checkout: the change breaks the app |
| `consumer owner/repo: skipped: REASON` | not tested: the clone failed, the app has no `scripts/check.sh`, it pins no toolkit, or it fails with its pinned toolkit too |

The exit status is 1 only when an app failed. A failed app means: fix
the toolkit change, or, when the break is wanted, say so in the pull
request and open the app's issue for the adoption
([shared code](shared-connection.md)). A skipped app is not proof of
anything; say in the pull request which apps were skipped and why.

`--work DIR` chooses where clones and logs go (default: a new temporary
folder, logs are kept), `--keep` keeps the clones, `--list` prints the
apps.

# What it does

1. The apps are the first column of the
   [Used by](shared-connection.md#used-by) table; there is no second
   list. A new app is in the check once it has its row.
2. The checkout becomes one commit of a throwaway repository: the files
   Git tracks or would add, as they are now, so uncommitted work is
   tested too and ignored files are not.
3. Each app's default branch is cloned (`--depth 1`) and its pins are
   pointed at that commit: the submodule whose address names
   `phosh-toolkit` (Cirro, FP6 Settings) and the `url` and `commit` of
   the `phosh-toolkit` module in a manifest at the top of the
   repository, which `scripts/check.sh` reads
   ([check command](check-command.md)). Every other tracked file that
   names the pinned commit (the workflows' `uses:`) gets the new one
   too, because apps test that their pins agree. The app's script is
   not changed.
4. The app's `scripts/check.sh` runs, with `test` where its usage line
   offers `[test … | lint]`: lint does not depend on the toolkit. So the
   app's tests run with this checkout's `lib/`, `precheck.sh`,
   `apt-install.sh` and `test-session.sh`.
5. `scripts/consumer_names.py` reads the app's Python files and the
   toolkit's modules without importing them: every `phosh_toolkit`
   module the app imports exists, every name of a `from … import` and
   every attribute of a module imported whole is defined there. It finds
   a removed or renamed name in code no test reaches.
6. An app that fails runs once more untouched, with the toolkit it
   pins. Only "passes there, fails here" is a failure; an app that is red
   on its own is skipped with its log.

# Limits

- The host's libraries, not the GNOME runtime's
  ([tests in the runtime](runtime-tests.md)).
- An app's tests that need a host the environment blocks fail in both
  runs and end as skipped.
- A test that fails now and then can turn a pass into "failed": run the
  app again before believing it.
- "Failed" compares with the app's pin, not with the toolkit's `main`:
  a break that an earlier, merged change brought stays red until the app
  adopts a tag with it (Semita below). To see whether it is this
  change, run the app from a checkout of `main` too.
- One run of an app's check is stopped after 40 minutes
  (`CHECK_CONSUMERS_TIMEOUT`, seconds).
- Not covered: the reusable workflows. A change to `flatpak.yml` or its
  scripts builds Pulsus in the self-test (job `app`).

# CI

The self-test runs the check for every pull request of the toolkit: job
`consumers-list` reads the table, `consumers (owner/repo)` runs one app
each and uploads its log. The jobs are for information: they have
`continue-on-error`, so a red one does not fail the run, and no ruleset
names them.

To make it required later: remove `continue-on-error`, add a job
`Consumers OK` that `needs: consumers` and fails unless its result is
`success` (as `Flatpak OK` does in `flatpak.yml`), add
`Consumers OK` to `.github/rulesets/main.json` in the same pull request
and tell the owner to re-import the ruleset
([branch protection](branch-protection.md)). Do that only after some
weeks without a false failure: a required check that an app's own flaky
test can turn red blocks every toolkit change.

# Measured

2027-01-01, a cloud session (Ubuntu 24.04, GTK 4.14, libadwaita 1.5),
the toolkit at `ecd949d` plus this change [^run]:

| App | Result |
|---|---|
| Ephyra, Nauta, Pulsus, Cirro, Mirage, Vestigia, Reperio, Pensum, FP6 Settings | passed |
| Semita | failed: `tests/test_settings.py::test_other_servers_are_told_apart` expects "This is not an address", the text of `route` at the `v0.27.0` it pins; the toolkit now says "Use an address like https://media.example.org". Not from this change: Semita meets it when it adopts a newer tag |
| Taberna | skipped: its check needs a running Docker daemon, with either toolkit |

All eleven repositories clone without a token. Mirage alone took under
two minutes; Ephyra and Nauta took much longer with two runs side by
side on the same host (not timed). The CI job runs one app per runner.

The first run also failed Mirage and Semita at their own tests that
manifest and workflows pin one toolkit commit
(`tests/test_metadata.py`); since then the script writes the snapshot's
commit wherever the app's files name the pinned one.

# Tests

`tests/test_check_consumers.py` runs the script against stand-in apps of
both kinds and stand-in toolkits in local repositories (no network);
`tests/test_consumer_names.py` the name check.

[^run]: scripts/check-consumers.sh for all eleven apps, 2027-01-01
