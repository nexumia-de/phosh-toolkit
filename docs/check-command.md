---
type: Playbook
title: One check command per repository
description: scripts/check.sh runs the test and lint steps of a repository's CI; the CI job calls the same script, and an app's script fetches the phosh-toolkit commit its manifest pins.
tags: [ci, testing, agents, toolkit]
generated: { by: claude-code/2.1.318, at: 2026-12-23T00:30:00Z }
sources:
  - id: issue161
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/161
    title: One check command per repository that runs exactly what CI's test job runs
  - id: issue171
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/171
    title: "examples/check.sh: two runs side by side fail at git init"
  - id: issue177
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/177
    title: "Apps' tests/conftest.py puts the sibling toolkit before the pinned commit"
---

# Why

The test jobs were inline workflow steps. A session had to rebuild them
by hand and often ran something slightly different, e.g. the tests
against the toolkit's current `main` instead of the pinned commit. On
2026-12-22, 9 of 64 firm reviews came back because `test` failed after
the reviewer's own push [^issue161].

# Use

```sh
scripts/check.sh
```

The path is the same in every repository. It installs missing apt
packages, stops at the first failure and prints `check: passed.` at the
end. Arguments go to the tests, for a narrow run while working:
`scripts/check.sh tests/test_ui.py -k header`.

In this repository the first argument picks the CI job (`validate` or
`lib`); without one both run (about two minutes, nearly all of it `lib`).

# What it does not cover

- The reusable Flatpak workflow: build, Flathub linter, REUSE,
  actionlint.
- Here also the external data checker's image (needs Docker) and the
  demo screenshots (need a Chromium of Playwright).
- The host stays what it is: other package versions than on the runner
  can still make a difference.

# An app adopts it

1. Copy [`examples/check.sh`](../examples/check.sh) to
   `scripts/check.sh`. Set `packages` to those of the test job and put
   the job's further steps (a downloaded schema, a second pin, Ruff)
   below the comment `Checks`.
2. Ignore `/.phosh-toolkit/` in `.gitignore`.
3. The test job becomes the checkout and one step
   `run: scripts/check.sh`. Keep the job's name: the ruleset requires it.
4. Where `tests/conftest.py` adds the sibling checkout
   (`../phosh-toolkit/lib`) to the path, use `sys.path.append(…)`, never
   `sys.path.insert(0, …)`: an inserted path wins over the script's
   `PYTHONPATH`, and in a cloud session the tests then run against the
   sibling's `main` instead of the pinned commit [^issue177]. To check,
   after one run of the script; it must print a path in `.phosh-toolkit`:

   ```sh
   PYTHONPATH=.phosh-toolkit/lib /usr/bin/python3.12 -c "import sys; sys.path.insert(0, 'tests'); import conftest, phosh_toolkit; print(phosh_toolkit.__path__)"
   ```

5. Name the command in the app's development docs instead of the single
   steps.

The script reads URL and commit from the manifest's `phosh-toolkit`
module, fetches that commit into `.phosh-toolkit/` and discards changes
made there. It drops an inherited `GIT_DIR` first: Git sets it for hooks
in a linked worktree, and it would turn these commands on the app's own
repository. Installing packages and validating metadata are the pinned
toolkit's `scripts/apt-install.sh` and `scripts/precheck.sh`; the fetch
cannot be shared, because nothing of the toolkit is there before it. An
app with the toolkit as a submodule runs `git submodule update --init`
in place of the fetch.

The script takes Python from Debian's own setting
(`/usr/share/python3/debian_defaults`): PyGObject is built for that
version, while the cloud hosts point `python3` and `/usr/bin/python3` at
another one.

Runs side by side work, also the first ones: one at a time prepares
`.phosh-toolkit/`, under a lock (`flock`) on that folder which ends
before the packages and the tests [^issue171]. The folder counts as set
up only when Git accepts its `.git` as a repository: Git passes over an
unfinished one up to the app's repository, and the checkout would land
there. The runs must pin the same commit. They also need a pinned
toolkit whose `apt-install.sh` skips installed packages (the tag after
v0.17.0); before, they meet at apt's lock.

Tests: `tests/test_app_check.py` runs the template against a stand-in
for the toolkit's repository, `tests/test_apt_install.py` the installer
with a stand-in for apt. Pulsus is the first app
(nexumia-de/pulsus); the others have an issue each, listed on issue 161.

[^issue161]: One check command per repository that runs exactly what CI's test job runs
[^issue171]: examples/check.sh: two runs side by side fail at git init
[^issue177]: Apps' tests/conftest.py puts the sibling toolkit before the pinned commit
