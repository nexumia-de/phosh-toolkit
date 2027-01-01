---
type: Playbook
title: Tests in the shipped runtime
description: scripts/test-in-runtime.sh and the input runtime-tests of the Flatpak workflow run an app's pytest suite inside its built Flatpak, on the GTK, libadwaita and Python users get; how an app adopts it and what each app's suite gave.
resource: ../scripts/test-in-runtime.sh
tags: [testing, flatpak, ci, runtime, gtk]
generated: { by: claude-code/2.1.358, at: 2027-01-01T20:35:00Z }
sources:
  - id: issue306
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/306
    title: Run app tests inside the shipped GNOME runtime in CI
  - id: cirro220
    resource: https://github.com/nexumia-de/cirro/issues/220
    title: "Three tests fail in the GNOME 51 runtime: toast cut off at Large Text, DMI refresh, icon lookup"
  - id: issue316
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/316
    title: "test-in-runtime.sh: a stopped run leaves processes behind; no way to test a toolkit checkout"
  - id: issue327
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/327
    title: "Runtime tests can crash in GTK's icon cache (race in GTK 4.24.2, exit code 139)"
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
  own sandbox with its permissions. Added are only the private session
  bus and display and, read-only, the checkout, pytest and the toolkit's
  test files: an app without network access has none in its tests, and a
  test that writes into the checkout fails (write to `tmp_path`).
- pytest comes from `scripts/runtime-test/requirements.txt`, because the
  runtime has none. The first run downloads it into
  `~/.cache/phosh-toolkit/runtime-test/<checksum of that file>`
  (`XDG_CACHE_HOME` counts); later runs need no package index. Delete the
  folder to download again.
- The last lines name the `phosh_toolkit` the tests ran with: the app's
  `pythonpath` may put a submodule (Cirro) before the bundle's.
- The session bus, the system bus, the display (Xvfb) and the home
  directory are its own: the user's app data is neither read nor
  changed, and no service of the host is reached.
- GTK's own input method replaces IBus, which the runtime picks on X11.
  With IBus every `Gtk.Text` and `Gtk.TextView` stayed in memory after
  its page closed (tried with a minimal window, GTK 4.24.2), and every
  test for [closed pages](closed-pages.md) with a text field failed.
  Phosh is Wayland and does not use that module.

- No icon is freed during a run ([GTK's icon cache](#gtks-icon-cache)).

## With a toolkit checkout

```sh
../phosh-toolkit/scripts/test-in-runtime.sh --toolkit ../phosh-toolkit de.nexumia.MyApp
```

runs the app's suite with the `phosh_toolkit` and the stand-in servers of
that checkout, uncommitted changes included, whatever the app pins. The
pytest plugin `scripts/runtime-test/phosh_toolkit_used.py` imports the
package before the app's tests can; `PYTHONPATH` alone loses against the
app's `pythonpath`. The run fails when the tests ended up with another
one. Two limits: a program that a test starts gets the checkout through
`PYTHONPATH` only, and the plugin does not see which one it took; modules
of the toolkit's `flatpak/` stay those of the bundle. The
[consumer check](consumer-check.md) does the same on the host's
libraries, for all apps.

## Stopping a run

Ctrl+C, SIGTERM and SIGHUP end every process of the run before the script
ends (130, 143, 129) [^issue316]. It finds them by the variable
`RUNTIME_TEST_RUN` in their environment, because GTK's image loaders,
started through the run's bus, have a session of their own and are not in
the script's process group. What does not end within two seconds is
killed. Only SIGKILL to the script itself still leaves the tests running.

## GTK's icon cache

GTK 4.24.2 can crash when a thread that loads an icon drops the last
reference to it while the main thread looks the same icon up: the dying
icon is still in the cache [^issue327]. The run then ends with exit code
139 and a C stack that starts with `gtk_icon_theme_lookup_icon`,
`choose_icon`, `real_choose_icon`.

The pytest plugin `scripts/runtime-test/keep_icons.py` prevents it: every
new icon takes a reference to itself, so none is freed. In the runtime on
x86_64, [^issue327]'s script as a test ended with 139 without the plugin
and passed with it. Limits:

- A program that a test starts does not have the plugin, and neither do
  installed apps.
- Icons of the time before the first test (made while pytest imports the
  tests) are not kept.
- A test cannot see that an icon is freed.
- If a later GTK does not allow it, the run goes on without and its last
  lines say `keep_icons: no effect`.

A run that ends with 139 is not repeated by itself: that would hide
crashes of the apps. With the plugin, look for the cause in the C stack.
The plugin goes when a runtime ships a fixed GTK
([#333](https://github.com/nexumia-de/phosh-toolkit/issues/333)).

## The toolkit's own tests

The script needs an installed app. The tests in `tests/lib` that need no
app run in the bare runtime (`flatpak install flathub
org.gnome.Platform//51`), with the pytest the script downloaded; in a
container also set `DBUS_SYSTEM_BUS_ADDRESS`, as the script does:

```sh
pytest=$(ls -d ~/.cache/phosh-toolkit/runtime-test/*/ | head -1)
dbus-run-session flatpak run --command=python3 --cwd="$PWD" \
  --filesystem="$PWD:ro" --filesystem="$pytest:ro" \
  --env=PYTHONPATH="lib:tests:$pytest" --env=PYTHONDONTWRITEBYTECODE=1 \
  org.gnome.Platform//51 -m pytest -p no:cacheprovider tests/lib/test_tracks.py
```

Do this after a change to `tracks.py`, `media.py` or `playbin.py`: two
tests in `test_tracks.py` are skipped on Ubuntu 24.04, whose GStreamer
crashes on the clip they play ([skipped tests](check-command.md#skipped-tests)).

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
- Exit code 139 with GTK's icon lookup in the C stack, with a toolkit
  before the plugin: [GTK's icon cache](#gtks-icon-cache).

# Results

On 2027-01-01 in a cloud session (root), x86_64, each app in its nightly
bundle of that evening with the sources of the same commit, GTK 4.24.2,
libadwaita 1.10.0, the checkout read-only and no network but the app's
own. aarch64 and GitHub's runners were not tried there.

| App | Commit | Result | Failures |
|---|---|---|---|
| Pulsus | `bea8608` | 160 passed; the same with `--toolkit` | |
| Mirage | `aa1e90a` | 294 passed, 3 skipped | |
| Cirro | `33cde6b` | 868 passed, 2 skipped | the three of [^cirro220] no longer fail |
| Vestigia | `f215ed5` | 181 passed, 5 skipped | |
| Taberna | `d34e561` | 796 passed | |
| Pensum | `1189cc4` | 961 passed, 3 failed, 11 errors, 34 skipped | all 14 need `git` |
| Reperio | `a2d5c59` | 965 passed, 5 failed, 2 errors, 4 skipped | the same numbers as with the checkout writable (`470d4c3`): 2 need `git`, at least 2 of the others the stable app id |
| Nauta | `2010260` (nexumia-de/nauta#256), its own build, run with the script as it was before #326 | 875 passed, 1 skipped (`xdotool`), one run of 9 minutes | before it, at `b093206` with `--toolkit`: 847 passed, 6 failed, 1 skipped: closed page (a [breakpoint's handlers](closed-pages.md#findings) kept it), row menu, swipe, reorder, selection (rows watched with Python's `weakref`), late login; without `test_uploads_ui.py`. Without `--toolkit` the two upload files could not import the WebDAV server |
| Ephyra | `529bee0` | with `--toolkit`: 666 passed, 2 failed | the light header over the video, one seek bar test. Complete for the first time: this checkout has the fix for #314, without which a player test hung |

Semita, Nuntius (Rust) and Ludus were not tried. FP6 Settings is not a
Flatpak.

[^issue306]: Run app tests inside the shipped GNOME runtime in CI
[^issue316]: test-in-runtime.sh: a stopped run leaves processes behind; no way to test a toolkit checkout
[^issue327]: Runtime tests can crash in GTK's icon cache (race in GTK 4.24.2, exit code 139)
[^cirro220]: Three tests fail in the GNOME 51 runtime: toast cut off at Large Text, DMI refresh, icon lookup
