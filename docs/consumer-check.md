---
type: Playbook
title: Consumer check
description: scripts/check-consumers.sh runs the checks of the apps that use the toolkit against a toolkit checkout, before the change is tagged; how it decides between the checkout, the app's pin and the base, what it skips, the CI job and how to make it required.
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

Before the pull request of any change to `lib/phosh_toolkit/` or
`scripts/` (not `examples/check.sh`: the apps run their own copies of
it, so the check does not exercise the template):

```sh
scripts/check-consumers.sh --base origin/main
```

Merge `origin/main` into the branch before ([limits](#limits)). All eleven apps take about 28 minutes, more than the 10 minutes a
session's command may run in the foreground: start it in the background
and read the lines when it ends, or run it per app. With names it checks
only those apps, which is enough while working on a module few apps use
(the [Used by](shared-connection.md#used-by) table says which):

```sh
scripts/check-consumers.sh --base origin/main cirro mirage
```

`--base` names the toolkit before the change. Without it an app that an
earlier, merged change broke is reported as failed too.

One line per app:

| Line | Meaning |
|---|---|
| `consumer owner/repo: passed` | the app's check and the name check pass with this checkout |
| `consumer owner/repo: failed (LOG)` | the app's check passes with the toolkit the app pins (and with the toolkit at `--base`) and fails with this checkout, or the app uses a name that only this checkout lacks: the change breaks the app |
| `consumer owner/repo: skipped: REASON` | no verdict: the clone failed, the app has no `scripts/check.sh`, it pins no toolkit, its check fails with its pinned toolkit too or at the base too, the names it misses here are missing with the pin or at the base as well, or the names could not be compared because the pinned toolkit was not fetched |

The exit status is 1 when an app failed and 0 when none did; 2 is a
wrong call and 3 means the script itself could not do its work
(`setsid`, `timeout` or `python3` missing; a snapshot, a copy of a
clone, pointing an app's pins at a snapshot or the name check itself
failed; the message names file, line and the app's log), with no
verdict for the apps left. A failed app means: fix
the toolkit change, or, when the break is wanted, say so in the pull
request and open the app's issue for the adoption
([shared code](shared-connection.md)). A skipped app is not proof of
anything; say in the pull request which apps were skipped and why.

Clones and logs go into a new folder `check-consumers.XXXXXX` that the
script makes in the temporary folder, or in `--work DIR`; it never
writes or removes anything else in `DIR`. The clones are removed after
each app and when the script ends or is stopped, the logs stay;
`--keep` keeps the clones, `--list` prints the apps. Ctrl-C or SIGTERM
stops the running check with what it started (except a process in a
process group of its own, as `setsid` and `timeout` make one), cleans up
and ends with status 130 or 143, without a line for the app it was at.

# What it does

1. The apps are the first column of the
   [Used by](shared-connection.md#used-by) table; there is no second
   list. A new app is in the check once it has its row.
2. The checkout becomes one commit of a throwaway repository: the files
   Git tracks or would add, as they are now, so uncommitted work is
   tested too and ignored files are not.
3. Each app's default branch is cloned (`--depth 1`) and its pins are
   pointed at that commit: the submodule whose address names
   `phosh-toolkit` (Cirro, FP6 Settings, Mirage, Taberna and Vestigia
   have one; the checks of the first two read it) and the `url` and
   `commit` of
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
6. The clones for all three runs are made and pointed at their toolkit
   before the first check starts, each from the untouched clone: an
   app's check changes its clone (it fetches the submodule), and the
   next run must not start from that.
   An app that does not pass runs once more untouched, with the
   toolkit it pins, and with `--base` its check runs a third time with
   the toolkit at that commit. The two parts are judged separately:
   - Names are lists: what is missing here, minus what is missing with
     the pin, minus what is missing at the base. Anything left fails
     the app, whatever its check did, so a name this change removes is
     found even when the check cannot run on this host (Taberna without
     Docker) and even when the base lacks other names already.
   - The check is one yes or no per run. Only "passes with the pin,
     passes at the base, fails here" is a failure. When it fails at the
     base too, the line says `fails at the base … too: no verdict on
     this change`: the change may have broken nothing or more of the
     same app, and the script cannot tell. Compare the failing tests in
     the log's three parts by hand then.
7. The app's check and the clone run in a session of their own without
   a terminal and with no input: a `sudo` that wants a password fails
   at once instead of waiting. A clone is stopped after 5 minutes.

# Limits

- The host's libraries, not the GNOME runtime's
  ([tests in the shipped runtime](runtime-tests.md#with-a-toolkit-checkout),
  one app at a time).
- An app's tests that need a host the environment blocks fail in both
  runs and end as skipped.
- A test that fails now and then can turn a pass into "failed": run the
  app again before believing it.
- A branch behind the base can get a false "failed": the base has a fix
  the branch lacks, so the app passes there and fails here. Merge
  `origin/main` into the branch first, then run with
  `--base origin/main`. In CI that is always so: the job tests the pull
  request's merge commit against `HEAD^1`, the `main` it was merged
  with.
- Without `--base`, "failed" compares only with the app's pin: a break
  that an earlier, merged change brought is reported for every later
  change until the app adopts a tag with it (Semita below).
- With `--base`, an app whose check fails at the base already gives no
  verdict on its check until it adopts a tag that fixes it: a change
  that breaks more of it is not caught there (the names still are).
- The names of the pinned toolkit are read from the folder the app's
  check fetched; when the check ends before it fetches one, a missing
  name cannot be compared and the line says `names not compared: the
  pinned toolkit was not fetched`.
- One run of an app's check is stopped after 40 minutes
  (`CHECK_CONSUMERS_TIMEOUT`, seconds).
- Not covered: the reusable workflows. A change to `flatpak.yml` or its
  scripts builds Pulsus in the self-test (job `app`).

# CI

The self-test runs the check for a pull request of the toolkit that
changes `lib/`, `scripts/`, the "Used by" table or the workflow itself,
and for a manual run; not for pushes to `main`. Job `consumers-list`
reads the table, `consumers (owner/repo)` runs one app each with
`--base HEAD^1`, the base the pull request's merge commit was made
with, and uploads its log. So a job is red only for what the pull
request itself breaks; a skipped app is a warning on the run. In a
manual run `HEAD^1` is only the commit before the branch's tip, so it
judges that one commit. The jobs
are for information: they have `continue-on-error`, so a red one does
not fail the run, and no ruleset names them. A red job is still a
finding to fix or to explain in the pull request.

To make it required later: remove `continue-on-error` and add a job
`Consumers OK` with `if: always()` that `needs` both `consumers-list`
and `consumers` and fails only when one of the two results is `failure`
or `cancelled`. `skipped` must pass: the path filter skips `consumers`
for a pull request that touches none of the paths, and a gate that
wants `success` would block every such pull request. Add `Consumers OK`
to `.github/rulesets/main.json` in the same pull request and tell the
owner to re-import the ruleset
([branch protection](branch-protection.md)). Do that only after some
weeks without a false failure: a required check that an app's own flaky
test can turn red blocks every toolkit change.

# Measured

2027-01-01, a cloud session (Ubuntu 24.04, GTK 4.14, libadwaita 1.5),
the toolkit at `ecd949d` plus this change [^run]:

| App | Result | Time |
|---|---|---|
| Ephyra | passed | 422 s |
| Nauta | passed | 464 s |
| Pensum | passed | 336 s |
| Cirro | passed | 86 s |
| Reperio | passed | 75 s |
| Vestigia | passed | 36 s |
| Pulsus, Mirage, FP6 Settings | passed | |
| Semita | failed without `--base`; with `--base origin/main` skipped, "fails at the base too: no verdict" (170 s for two runs) | |
| Taberna | skipped: its check needs a running Docker daemon, with either toolkit | |

All eleven repositories clone without a token.

Semita: `tests/test_settings.py::test_other_servers_are_told_apart`
expects "This is not an address". That is Semita's own text
(`semita/api/address.py`) for the plain `ValueError` that
`route.normalize()` let through at the `v0.27.0` it pins. Since
nexumia-de/phosh-toolkit#269 (`v0.28.0`) `normalize()` raises
`AddressError` with the toolkit's text "Use an address like
https://media.example.org", which Semita passes on. Semita meets this
when it adopts `v0.28.0` or later; it is not from the change measured
here, which is why `--base` exists.

The first run also failed Mirage and Semita at their own tests that
manifest and workflows pin one toolkit commit
(`tests/test_metadata.py`); since then the script writes the snapshot's
commit wherever the app's files name the pinned one.

Planted breaks, not committed, each with `--base origin/main`:

- `release_notes.add_to` renamed, Pulsus: `failed`, exit status 1; the
  log ends with `only this checkout lacks` and
  `pulsus/main.py:154: phosh_toolkit.release_notes has no add_to`.
- `closing.Closer.follow()` made to do nothing, Semita: `skipped: fails
  at the base origin/main too: no verdict on this change`, exit status
  0. No name is lost, so only the check could tell, and Semita's check
  fails at the base already (1 test; 7 with the plant, 0 with its pin,
  as the log's three parts show). This is the limit named above: the
  break is in the log, not in the verdict.
- `weak.weakly()` made to call nothing, Cirro (a submodule app):
  `failed`, exit status 1: 83 of Cirro's tests fail with the plant, none
  with its pin and none at the base. Before the clone for the base was
  prepared ahead of the pinned check, this was reported as skipped.
- A comment added to `weak.py`, Pulsus: `passed`.

# Tests

`tests/test_check_consumers.py` runs the script against stand-in apps of
both kinds and stand-in toolkits in local repositories (no network),
among them a check that sleeps, for the signals and the time limit;
`tests/test_consumer_names.py` the name check.

[^run]: scripts/check-consumers.sh for all eleven apps, 2027-01-01
