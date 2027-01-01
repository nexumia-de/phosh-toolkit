---
type: Playbook
title: One check command per repository
description: scripts/check.sh runs the test and lint steps of a repository's CI; the CI job calls the same script, and an app's script fetches the phosh-toolkit commit its manifest pins.
tags: [ci, testing, agents, toolkit]
generated: { by: claude-code/2.1.318, at: 2026-12-23T07:45:00Z }
sources:
  - id: issue161
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/161
    title: One check command per repository that runs exactly what CI's test job runs
  - id: issue171
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/171
    title: "examples/check.sh: two runs side by side fail at git init"
  - id: issue178
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/178
    title: "examples/check.sh: dbus-run-session with the real XDG_RUNTIME_DIR can unmount the document portal"
  - id: issue177
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/177
    title: "Apps' tests/conftest.py puts the sibling toolkit before the pinned commit"
  - id: issue283
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/283
    title: "Tests: Wi-Fi name lookup and folder picker are never executed; silent skips are not guarded"
  - id: issue295
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/295
    title: "CI skips the web view and mount tests: runners forbid user namespaces"
  - id: issue332
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/332
    title: "Media's select-streams can abort the app in GStreamer 1.28 (short clip with sound and video)"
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

# Skipped tests

In this repository a skipped test fails the run: most skips mean that a
package is missing, and one dropped from the `apt` list would turn whole
files off unnoticed [^issue283]. The pytest plugin
[`tests/skip_guard.py`](../tests/skip_guard.py), which only the check
command loads, lists the reasons that may skip. There are two:

- The host forbids unprivileged user namespaces, as Ubuntu 24.04 does
  through AppArmor. The web view tests (`needs_webkit`) and the mount test
  of `test-session.sh` need them.
- The host's GStreamer is older than 1.28. Ubuntu 24.04's 1.24.2 crashes on
  clips of half a second, which two tests in `tests/lib/test_tracks.py`
  play [^issue332]. So CI does not run these two; run them in the GNOME
  runtime after a change to `tracks.py`, `media.py` or `playbin.py`
  ([how](runtime-tests.md#the-toolkits-own-tests)).

In GitHub Actions (`GITHUB_ACTIONS=true`) the first is not accepted: the jobs
`validate` and `lib` first run
`sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0`, so these
tests run there too, and the check fails if that step is lost or stops
working [^issue295]. On an own Ubuntu computer the same command turns
them on until the next restart; it lifts a protection of the whole
system, so the check command does not do it by itself. `pytest` called
directly still only reports skips.

# What it does not cover

- The reusable Flatpak workflow: build, Flathub linter, REUSE,
  actionlint.
- Here also the external data checker's image (needs Docker) and the
  demo screenshots (need a Chromium of Playwright).
- The host stays what it is: other package versions than on the runner
  can still make a difference.
- Ubuntu's GTK, libadwaita and Python, not those the app ships with:
  [tests in the shipped runtime](runtime-tests.md).
- Here also the apps: a change to the toolkit is tested against them
  with `scripts/check-consumers.sh`, before the pull request
  ([consumer check](consumer-check.md)).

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
repository. Installing packages, validating metadata and the session for
the tests are the pinned toolkit's `scripts/apt-install.sh`,
`scripts/precheck.sh` and `scripts/test-session.sh` (in the tag after
v0.19.0); the fetch cannot be shared, because nothing of the toolkit is
there before it. An app with the toolkit as a submodule runs
`git submodule update --init` in place of the fetch.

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

# The session of the tests

[`scripts/test-session.sh`](../scripts/test-session.sh) runs a command
with its own session bus, a virtual display and an empty private
`XDG_RUNTIME_DIR`, so the check can also run inside a real desktop or
Phosh session. Do not call `dbus-run-session` alone there: it keeps the
real runtime directory, and a document portal started on the new bus
then works on the user's own mount `/run/user/<uid>/doc`. On the owner's
phone that unmounted it and Flatpak apps stopped starting (2026-12-10,
fp6-settings' `AGENTS.md`) [^issue178].

Tried on 2026-12-23 with xdg-desktop-portal 1.18.4 (Ubuntu 24.04), a
portal running in an outer session and a second one started inside:

| Second session | As root | As a normal user |
| --- | --- | --- |
| real runtime directory | mounts over the first portal until it ends | fails to mount |
| `test-session.sh` | own mount, the first untouched | own mount, the first untouched |

The unmounting itself did not happen with this version, and nothing was
tried on the phone.

The private directory is removed with `rm --one-file-system`. A portal
in the new session shares the user's document list, and deleting a file
through its mount deletes the original (tried with a file made for it),
so the removal must never enter a mount that is still there. The portal
unmounts a moment after its bus ended; the script tries again for two
seconds and otherwise leaves the folder and says so.

# Tests

`tests/test_app_check.py` runs the template against a stand-in for the
toolkit's repository, `tests/test_apt_install.py` the installer with a
stand-in for apt, `tests/test_test_session.py` the session with stand-ins for bus, display and mount; the mount test skips itself where
user namespaces are forbidden (not in CI), `tests/test_skip_guard.py` the guard against
skips. Pulsus is the first app
(nexumia-de/pulsus); the others have an issue each, listed on issue 161.

[^issue161]: One check command per repository that runs exactly what CI's test job runs
[^issue171]: examples/check.sh: two runs side by side fail at git init
[^issue178]: examples/check.sh: dbus-run-session with the real XDG_RUNTIME_DIR can unmount the document portal
[^issue177]: Apps' tests/conftest.py puts the sibling toolkit before the pinned commit
[^issue283]: Tests: Wi-Fi name lookup and folder picker are never executed; silent skips are not guarded
[^issue332]: Media's select-streams can abort the app in GStreamer 1.28 (short clip with sound and video)
[^issue295]: CI skips the web view and mount tests: runners forbid user namespaces
