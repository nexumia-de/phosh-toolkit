---
type: Playbook
title: Tests in the GNOME runtime
description: scripts/test-in-runtime.sh runs an app's pytest inside its installed Flatpak, with the runtime's GTK, libadwaita and Python instead of the host's; what was measured, what it needs and what is not wired into CI yet.
tags: [testing, flatpak, runtime, gtk, ci]
resource: ../scripts/test-in-runtime.sh
generated: { by: claude-code/2.1.358, at: 2027-01-01T00:00:00Z }
sources:
  - id: run
    resource: ../scripts/test-in-runtime.sh
    title: scripts/test-in-runtime.sh with Cirro 0.9.1 from flatpak.nexumia.de and org.gnome.Platform 51 in a cloud session, 2027-01-01
---

# Why

`scripts/check.sh` runs the tests with the host's libraries: on Ubuntu
24.04 that is GTK 4.14, libadwaita 1.5, libshumate 1.2 and Python 3.12.
The Flatpak ships the GNOME 51 runtime: GTK 4.24.2, libadwaita 1.10,
Python 3.14 and the app's own modules. A layout test that passes on the
host says nothing certain about the app on the phone. Before
2027-01-01 no test ran inside the runtime: the Flatpak workflow only
builds, lints and takes the release screenshots there
([screenshot testing](screenshot-testing.md)).

# Use

In the app's checkout, with the app installed:

```sh
../phosh-toolkit/scripts/test-in-runtime.sh de.nexumia.Cirro
```

More arguments go to pytest. `--toolkit ../phosh-toolkit` before the app
id puts that checkout's `lib/` before the `phosh_toolkit` in the bundle.

What comes from where:

| From the checkout | From the Flatpak |
|---|---|
| the tests, the app's Python package (pytest's `pythonpath`) | GTK, libadwaita, Python, fonts of the runtime |
| the toolkit, if the app's `pyproject.toml` or `--toolkit` names one | the app's modules (libshumate, h5py, …) and otherwise its `phosh_toolkit` |

The app comes from the shared repository or from a local build
([Flatpak build and install](flatpak-workflow.md)):

```sh
flatpak install --user https://flatpak.nexumia.de/de.nexumia.Cirro.flatpakref
```

# What it needs

- `flatpak` with user namespaces. In the cloud sessions of 2027-01-01
  `bwrap` works.
- A system bus: `flatpak run` fails with `Could not connect: No such
  file or directory` without one. Runners and desktops have it; in a
  bare container the script stops and names the command
  (`mkdir -p /run/dbus && dbus-daemon --system --fork`).
- The hosts `dl.flathub.org` (runtime) and `flatpak.nexumia.de` (app)
  for the install, and the Python package index once: the runtime has
  neither pytest nor pip, so the script downloads the pure-Python
  versions pinned in `scripts/runtime-test/requirements.txt` with the
  host's pip into `~/.cache/phosh-toolkit/` and puts them on the
  sandbox's `PYTHONPATH`. `TEST_IN_RUNTIME_PYTEST` names a folder that
  has them already.
- About 2.5 GB on disk for the runtime, its extensions and one app.

The sandbox gets the checkout read-write, the session bus and the X
server of `test-session.sh` (`--socket=session-bus --socket=x11`) and
`PHOSH_TOOLKIT_TEST_KEYRING=memory`; nothing else is opened beyond the
app's own permissions.

# Measured

Cirro at its default branch, in the installed Cirro 0.9.1, 2027-01-01
[^run]:

| Where | Result |
|---|---|
| host (`scripts/check.sh test`; GTK 4.14, libadwaita 1.5, Python 3.12) | all pass |
| runtime (GTK 4.24.2, libadwaita 1.10, Python 3.14), 67 s | 505 passed, 2 failed, 2 skipped |

The two failures, the same in three runs, while both tests pass on the
host in the same clone:

- `tests/test_locate.py::test_the_toast_fits_the_phone[StartLocation failed-1.25]`:
  the toast is ellipsized at text scale 1.25 with the runtime's
  libadwaita and fonts. A real difference of the kind the host cannot
  show.
- `tests/test_icons.py::test_layers_icon_is_recoloured`: the icon theme
  finds the icon the bundle installed in `/app/share/icons` before the
  checkout's `data/`. That is the setup, not the app: a test that
  compares a path with the checkout's must expect the installed file
  too.

So the first run in the runtime is not green, and each app has to look
at its own failures once.

# Not done yet

- No app's `scripts/check.sh` and no workflow calls the script. The
  place in CI is after the build of the Flatpak workflow, where runtime
  and bundle are there already; that changes a workflow every app's
  required check runs in, so it starts as an input that is off by
  default and is decided per app after its first run is clean.
- aarch64 was not tried.
- `xvfb-run` sometimes prints `problem while cleaning up temporary
  directory` after the tests; the result of the tests was not affected
  in the runs here.

# Tests

`tests/test_test_in_runtime.py` runs the script with stand-ins for
flatpak, pip, the bus and the X server and compares what it asks flatpak
to run.

[^run]: scripts/test-in-runtime.sh with Cirro 0.9.1 and org.gnome.Platform 51, 2027-01-01
