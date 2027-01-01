---
type: Playbook
title: Tests in the shipped runtime
description: scripts/test-in-runtime.sh and the input runtime-tests of the Flatpak workflow run an app's pytest suite inside its built Flatpak, on the GTK, libadwaita and Python users get; how an app adopts it and what each app's suite gave.
resource: ../scripts/test-in-runtime.sh
tags: [testing, flatpak, ci, runtime, gtk]
generated: { by: claude-code/2.1.358, at: 2027-01-01T14:30:00Z }
sources:
  - id: issue306
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/306
    title: Run app tests inside the shipped GNOME runtime in CI
  - id: cirro220
    resource: https://github.com/nexumia-de/cirro/issues/220
    title: "Three tests fail in the GNOME 51 runtime: toast cut off at Large Text, DMI refresh, icon lookup"
---

# Why

An app's test job ([check command](check-command.md)) runs on Ubuntu
24.04: GTK 4.14, libadwaita 1.5, Python 3.12. The Flatpak ships with the
GNOME 51 runtime: GTK 4.24, libadwaita 1.10, Python 3.14. A difference
between the two reaches users unseen [^issue306], e.g. a toast that is cut off at
Large Text only with the newer libadwaita [^cirro220].

# Use

```sh
../phosh-toolkit/scripts/test-in-runtime.sh de.nexumia.MyApp
```

Run it in the app's checkout. The app must be installed, built from the
same commit (`flatpak-builder --user --install …`) or from a bundle;
further arguments go to pytest. Use the stable app, not `.Devel`: a test
that compares the app id fails in the nightly one.

- The app's code and tests come from the checkout, `phosh_toolkit`, the
  bundled modules and the runtime from the installed app, in the app's
  own sandbox with its permissions, plus the network and the checkout.
- pytest comes from `scripts/runtime-test/requirements.txt`, because the
  runtime has none.
- The session bus, the system bus, the display (Xvfb) and the home
  directory are its own: the user's app data is neither read nor
  changed, and no service of the host is reached.
- GTK's own input method replaces IBus, which the runtime picks on X11.
  With IBus every `Gtk.Text` and `Gtk.TextView` stayed in memory after
  its page closed (tried with a minimal window, GTK 4.24.2), and every
  test for [closed pages](closed-pages.md) with a text field failed.
  Phosh is Wayland and does not use that module.

# In CI

The reusable [Flatpak workflow](flatpak-workflow.md) has the input
`runtime-tests`:

| Value | Meaning |
|---|---|
| `off` (default) | no job |
| `report` | the suite runs; a failure is a warning on the run, *Flatpak OK* stays green |
| `require` | a failure fails *Flatpak OK*, which the ruleset requires |

The jobs *Tests in the runtime (x86_64)* and *(aarch64)* install the
bundle the build job just made, so nothing is built twice. aarch64 is the
phone's architecture, and nothing else in CI runs the app on it. A tag's
release does not wait for them: its commit was merged with them.

Why a job of this workflow and not a workflow of its own: the built app
is already there, and an app changes one line. Why off by default: the
workflow is every app's required check, and not every suite passes yet
(below); an app turns it on when its suite does.

The toolkit's self-test requires it for Pulsus whenever the workflow or a
script changes.

# An app adopts it

1. Update the toolkit pin to a tag that has the input.
2. Run the script and sort each failure: a fault users see is fixed in
   the app; a test that needs something only the host has is skipped
   there with the reason.
3. Set `runtime-tests: require`. `report` is for the time in between:
   nobody has to look at its warning.

What tests trip over in the runtime:

- No `git`, `gjs` or other development tools.
- Files the app's `scripts/check.sh` downloads first are missing.
- The toolkit's `tests/lib` (`webdav_server.py`) is not part of the
  installed package. The script names it in `PHOSH_TOOLKIT_TESTS`:
  `os.environ.get("PHOSH_TOOLKIT_TESTS") or <the path beside the package>`.
- An icon is found in `/app` before the checkout's.
- Fixed waits: the suites take longer than on the host.

# Results

On 2027-01-01 in a cloud session, x86_64, each app's `main` in its
nightly bundle of that day, GTK 4.24.2, libadwaita 1.10.0. aarch64 and
GitHub's runners were not tried there.

| App | Commit | Result | Failures |
|---|---|---|---|
| Pulsus | `afdc1d3` | 160 passed | |
| Mirage | `ca25a2f` | 294 passed, 3 skipped | |
| Cirro | `be208e4` | 772 passed, 2 failed, 2 skipped | the toast cut off at Large Text, and the icon found in `/app`. The DMI refresh test that failed before [^cirro220] passed |
| Vestigia | `8730dc1` | 179 passed, 6 failed, 1 skipped | 3 need the GPX schema, 1 `git`; 2 compare a subtitle with an apostrophe with its markup |
| Taberna | `68a781a` | 791 passed, 5 failed | the 5 were IBus (above); that file passes since |
| Pensum | `e749b48` | 960 passed, 4 failed, 11 errors, 34 skipped | `git`; 1 was a closed page, that file passes since |
| Reperio | `470d4c3` | 965 passed, 5 failed, 2 errors, 4 skipped | 2 need `git`, at least 2 of the others the stable app id |
| Nauta | `2010260` (nexumia-de/nauta#256) | 875 passed, 1 skipped (`xdotool`), one run of 9 minutes | before it, at `2244cdc`, 5 failed: rows watched with Python's `weakref`, and a [breakpoint's handlers](closed-pages.md#findings) that kept the closed page |
| Ephyra | `ad17400` | not complete | one player test hung in `playbin.shut_down()`, one seek bar test fails; with the fix for #314 the 41 tests of seven player files pass (`c60c28e`); the closed pages (39) pass, the uploads (38) with `PHOSH_TOOLKIT_TESTS` |

Semita, Nuntius (Rust) and Ludus were not tried. FP6 Settings is not a
Flatpak.

The runs of Cirro, Vestigia, Taberna, Pensum and Reperio above were made
before the script replaced IBus; only the named files were run again.

[^issue306]: Run app tests inside the shipped GNOME runtime in CI
[^cirro220]: Three tests fail in the GNOME 51 runtime: toast cut off at Large Text, DMI refresh, icon lookup
