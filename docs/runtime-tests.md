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

More arguments go to pytest. The last line of the output says which
`phosh_toolkit` the tests imported. `--toolkit ../phosh-toolkit` before
the app id makes it that checkout's `lib/`: the package is imported
before pytest reads the app's `pythonpath` setting, which otherwise
puts the app's own toolkit folder first (`toolkit/lib` in Cirro,
`.phosh-toolkit/lib` in Taberna), and the run fails if another one was
used after all.

What comes from where:

| From the checkout | From the Flatpak |
|---|---|
| the tests, the app's Python package (pytest's `pythonpath`) | GTK, libadwaita, Python, fonts of the runtime |
| the toolkit, if `--toolkit` or else the app's `pyproject.toml` names one | the app's modules (libshumate, h5py, …) and otherwise its `phosh_toolkit` |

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
  (`mkdir -p /run/dbus && rm -f /run/dbus/pid && dbus-daemon --system --fork`).
  It asks the bus, because a stopped one leaves its socket and its pid
  file behind.
- The hosts `dl.flathub.org` (runtime) and `flatpak.nexumia.de` (app)
  for the install, and the Python package index once: the runtime has
  neither pytest nor pip, so the script downloads the pure-Python
  versions pinned in `scripts/runtime-test/requirements.txt` with the
  host's pip into `~/.cache/phosh-toolkit/` and puts them on the
  sandbox's `PYTHONPATH`. `TEST_IN_RUNTIME_PYTEST` names a folder that
  has them already.
- About 2.5 GB on disk for the runtime, its extensions and one app.

# What the sandbox gets

- The checkout, pytest, the runner and the folder of `--toolkit`
  read-only (pytest's cache and bytecode files are off), and the X
  server of `test-session.sh` (`--socket=x11`). Nothing else beyond the
  app's own permissions: the session bus stays filtered as for the app.
  Cirro's results are the same with a writable checkout and the whole
  session bus.
- A home folder of its own. Flatpak mounts `~/.var/app/<id>/` writable
  into every run of an app, and a user's real data is there (a location
  history in Vestigia); pointing the XDG variables elsewhere would only
  keep well-behaved code away from it. So the script runs flatpak with
  `HOME` set to a new temporary folder, removed after the run, and with
  `FLATPAK_USER_DIR` naming the real installation so that the app is
  still found. The sandbox's `~/.var/app/<id>` and `/var/data` are then
  in that folder. Checked with Cirro and a test that writes to
  `~/.var/app/de.nexumia.Cirro`, `/var/data`, `$XDG_DATA_HOME` and
  `$XDG_CACHE_HOME`: all four land in the temporary home, the real
  folder has the same files as before and none is newer
  (`find -newer`), and the temporary home is gone afterwards.
  What the app's own permissions open outside the home folder (a
  `--filesystem` path, a portal, the network) stays open to the tests.
- `PHOSH_TOOLKIT_TEST_KEYRING=memory`.

Ctrl-C or SIGTERM to the script stops the tests with their X server,
bus and sandbox (they run in a session of their own), then what left
that session: services the run's bus started and the sandboxes they
made for the app, such as GTK's image loaders, found by the run's home
folder in their environment. Checked with Cirro's suite stopped after
40 s: status 143, no process and no temporary home left.

# Measured

Cirro at `1cec5ec` (its default branch on 2027-01-01), in the installed
Cirro 0.9.1 [^run]:

| Where | Result |
|---|---|
| host (`scripts/check.sh test`; GTK 4.14, libadwaita 1.5, Python 3.12) | all pass |
| runtime (GTK 4.24.2, libadwaita 1.10, Python 3.14), 89 to 95 s | 692 passed, 3 failed, 2 skipped |

In every run, also with a writable checkout and the whole session bus:

- `tests/test_locate.py::test_the_toast_fits_the_phone[StartLocation failed-1.25]`:
  the toast is ellipsized at text scale 1.25 with the runtime's
  libadwaita and fonts. A real difference of the kind the host cannot
  show.
- `tests/test_icons.py::test_layers_icon_is_recoloured`: the icon theme
  finds the icon the bundle installed in `/app/share/icons` before the
  checkout's `data/`. That is the setup, not the app: a test that
  compares a path with the checkout's must expect the installed file
  too.
- One test of `tests/test_dmi_source.py`, not always the same
  (`test_refreshes_while_the_window_stays_open` in three runs,
  `test_age_is_checked_without_the_network` in one): it fails in the
  whole suite and the file passes alone; not looked into.

An earlier commit of Cirro (507 tests, not noted which) had the first
two.

So the first run in the runtime is not green, and each app has to look
at its own failures once.

# Open

- Calling the script from CI, and aarch64: nexumia-de/phosh-toolkit#306.
- The three failures of Cirro above: nexumia-de/cirro#220.

# Tests

`tests/test_test_in_runtime.py` runs the script with stand-ins for
flatpak, pip, the bus and the X server and compares what it asks flatpak
to run, and `runtime-test/run_pytest.py` with the host's pytest and two
stand-in toolkits.

[^run]: scripts/test-in-runtime.sh with Cirro 0.9.1 and org.gnome.Platform 51, 2027-01-01
