---
type: Playbook
title: Flatpak build and install workflow
description: How to build Flatpak bundles locally and in CI for x86_64 and aarch64, publish the stable (tags) and nightly (main) channels, and install them on the phone.
resource: ../.github/workflows/flatpak.yml
tags: [flatpak, build, ci, install, aarch64, release, nightly]
generated: { by: claude-code/2.1.310, at: 2026-10-25T16:00:00Z }
sources:
  - id: flatpak-builder
    resource: https://docs.flatpak.org/en/latest/flatpak-builder.html
    title: Flatpak documentation, flatpak-builder
  - id: flatpak-bundles
    resource: https://docs.flatpak.org/en/latest/single-file-bundles.html
    title: Flatpak documentation, single-file bundles
---

# Overview

Every app ships as a Flatpak (see the
[decision record](decisions/flatpak-distribution.md)). Each app repository
contains a manifest named after its app id, e.g.
`de.nexumia.MyApp.yml`, using the GNOME runtime from Flathub.

# Manifest conventions

- `runtime: org.gnome.Platform`, `sdk: org.gnome.Sdk`, current stable
  `runtime-version` (51 as of 2026-10). Bump it together with all apps.
- `finish-args`: `--share=ipc`, `--socket=wayland`,
  `--socket=fallback-x11`, `--device=dri`; add more only when needed and
  explain why in the app's docs.
- Install the `.desktop` file, metainfo and icon under the app id.
- A minimal working manifest is
  [`examples/de.nexumia.PhoshDemo.yml`](../examples/de.nexumia.PhoshDemo.yml).

# Local build (x86_64)

```sh
flatpak-builder --user --install-deps-from=flathub --force-clean \
  --install build-dir de.nexumia.MyApp.yml
flatpak run de.nexumia.MyApp
```

`setup.sh` adds the Flathub remote **system-wide**. For `--user` builds
also add it for the user:
`flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo`.
Without `--user`, flatpak-builder installs dependencies system-wide.[^flatpak-builder]

Inside containers without FUSE, add `--disable-rofiles-fuse`.

flatpak-builder runs `appstreamcli compose` on the host. It needs the SVG
gdk-pixbuf loader from `librsvg2-common` to read SVG icons. That package
is only a Recommends of the appstream stack, so with
`--no-install-recommends` the build fails with `file-read-error` and
`filters-but-no-output`. `setup.sh` and the reusable workflow install it
explicitly.

The same applies to `elfutils`: flatpak-builder strips every ELF file a
module installs with `eu-strip`. Without it, the first module with
compiled code fails with `Failed to execute child process "eu-strip"`.
Apps that only install scripts (like the demo) never hit this.

`appstreamcli compose` also downloads every screenshot URL of the
metainfo and drops each one it cannot fetch, without an error. A tag
run attaches its screenshots to the GitHub Release only after the
build, so every release up to toolkit v0.3.0 shipped without
screenshots in the repository's AppStream data and GNOME Software
showed none (found 2026-11-04 in `https://flatpak.nexumia.de/repo/`:
Cirro 0.3.0's metainfo lists four, the published data none). The
reusable workflow therefore puts a wrapper `appstreamcli` first in
`PATH` for the build that adds `--no-net` to `compose`; the URLs stay
as written, and the Screenshots step checks that every listed shot is
taken. `setup.sh`
and the reusable workflow install it explicitly.

# Bundle

```sh
flatpak-builder --repo=repo --force-clean build-dir de.nexumia.MyApp.yml
flatpak build-bundle repo MyApp.flatpak de.nexumia.MyApp \
  --runtime-repo=https://dl.flathub.org/repo/flathub.flatpakrepo
```

`--runtime-repo` lets the phone fetch the GNOME runtime from Flathub when
installing the bundle.[^flatpak-bundles]

# CI build (x86_64 and aarch64)

App repositories call the reusable workflow; see
[toolkit usage](toolkit-usage.md). It builds natively on `ubuntu-24.04`
(x86_64) and `ubuntu-24.04-arm` (aarch64), installs `flatpak` and
`flatpak-builder` from apt, lifts Ubuntu's AppArmor restriction on
unprivileged user namespaces (needed by bubblewrap), caches
`.flatpak-builder` (one cache entry per architecture, variant and hash
of the caller's resolved manifest, `flatpak-builder --show-manifest`
(not the nightly one, whose build label changes with every commit), which
inlines included module files such as `toolkit/flatpak/libshumate.yml`
and source JSON such as cargo sources; the entry is refreshed when any
of them changes. Local files a source names by `path:` (patches) are not
in the hash, so a changed patch alone rebuilds its module without a new
entry), builds with
`--bundle-sources` and uploads `<bundle>-<arch>.flatpak` plus the source
bundle `<bundle>-sources-<arch>.flatpak` (runtime `<app id>.Sources`) as
an artifact named `<bundle>-<arch>`.

Reference the workflow under the repository's current owner,
`nexumia-de/phosh-toolkit`. The redirect from the old name
`suitably/phosh-toolkit` resolves `@main`, but a call to a branch
(`@<branch>`, e.g. to try a toolkit pull request from an app) failed at
startup without any job or log (2026-10-25).

Licence gates (see [licensing](licensing.md)): the `reuse` job runs
`reuse lint`; before the build, every module except the app must be
listed in `dependencies-doc` (default `docs/dependencies.md`); after the
build, every such module must have files in
`/app/share/licenses/<app id>/<module>/`. Apps without third-party
modules skip the last two checks.

# Precheck and Flatpak OK

Two jobs frame the reusable workflow (issue 18).

**Precheck** runs first, in about a minute; the Flathub linter and the
builds start only when it passed, so a mistake that a build would show
after many minutes costs seconds:

- `scripts/check-pin.sh`: a caller on a branch, or with a stale
  `toolkit-ref`, fails ([pinning](toolkit-usage.md#pinning-the-toolkit));
- `scripts/check-release-commit.sh`, only on a tag that will be released:
  its commit must be on the default branch
  ([release channels](#release-channels));
- actionlint 1.7.9 on the caller's `.github/workflows/` (syntax,
  expressions, job wiring; without its shellcheck and pyflakes passes,
  so a style finding in a `run:` script never stops a build);
- `scripts/precheck.sh` on the files matching the input `metadata`
  (default `data/*`): `appstreamcli validate --no-net` on every
  `*.metainfo.xml`, `desktop-file-validate` and the
  `X-Purism-FormFactor=…mobile;` check ([Phosh](phosh.md)) on every
  `*.desktop`. Templates (`*.in`) are skipped; a repository without such
  files (Nuntius, a fork with `.in.in` templates) passes with a notice;
- `scripts/check_pins.py` on the manifest: a warning, never a failure,
  when the app names the toolkit at different refs
  ([pinning the toolkit](toolkit-usage.md#pinning-the-toolkit)). Added
  on 2027-01-01 and tested with `tests/test_check_pins.py`; the step
  itself was not run in GitHub Actions before its pull request.

`release.py check` is not part of it: the release workflow's *Changelog*
job already runs it in seconds.

**Flatpak OK** runs last and always. It fails when any job of the
workflow failed or was cancelled and passes when they passed or were
skipped (release and nightly jobs are skipped on pull requests). It is
the only check of this workflow that a branch ruleset requires
([branch protection](branch-protection.md)), so jobs can be added or
renamed here without changing the ruleset of every repository.

With `runtime-tests: require` a failing test of the app inside the built
Flatpak fails it, too ([tests in the shipped runtime](runtime-tests.md)).

Neither job needs a permission beyond `contents: read`; callers grant
what they granted before.

Checked on 2026-11-22: `scripts/precheck.sh` passes on the current
`main` of Cirro, Ephyra, Nauta, Nuntius, Pensum, Pulsus and Vestigia.
actionlint could not be run in the cloud session; it first ran in the
toolkit's self-test, on the toolkit's own workflows
([owner checks](owner-checks.md)). There it reported
`job.workflow_sha` as unknown (actionlint 1.7.12 does not know that
property yet); `.github/actionlint.yaml` of this repository ignores
that one message. Apps do not use the property and need no such file.
Since 2027-01-01 the same goes for `workflow_repository` and
`workflow_ref`; the one pattern in that file covers all three.

# Flathub linter

The job *Flathub linter* runs `flatpak-builder-lint manifest` from
Flathub's `org.flatpak.Builder` on every run. It checks what reviewers
check on Flathub: permissions (e.g. `--socket=x11` next to
`fallback-x11`, `flatpak-spawn` access), module and metadata wiring,
app id and file names. One rule is excepted, through a file written
with the app's id (the linter's user exceptions are per app id; `"*"`
is not accepted):

| Rule | Why excepted |
|---|---|
| `appid-url-not-reachable` | Flathub's ownership check that `https://<domain of the app id>` serves a page; our repository is not Flathub. |

It lints the app manifest and the generated Flathub submission manifest
([Flathub readiness](flathub.md)).

Found when running it on Cirro and the demo app (2026-10-25, linter from
Flathub `stable`): the manifests are clean. The `repo` check on a built
repository adds two Flathub-only findings, which is why CI runs the
`manifest` check only: `appstream-screenshots-not-mirrored-in-ostree`
(Flathub copies screenshots into its repository; ours stay on the GitHub
Release, see [releases](releases.md)) and `metainfo-missing-screenshots`
(true until an app's first release lists them).

Locally (in the cloud dev container also add
`--filesystem=/root/.ccr:ro --env=SSL_CERT_FILE=/root/.ccr/ca-bundle.crt`,
and the domain check fails there because the proxy blocks `nexumia.de`):

```sh
flatpak install --user flathub org.flatpak.Builder
flatpak run --command=flatpak-builder-lint org.flatpak.Builder manifest de.nexumia.MyApp.yml
```

# Release features

With a `release.toml` (input `release-config`, default `release.toml`)
the workflow also:

- takes the declared screenshots from the built x86_64 Flatpak (phone
  and desktop size, light and dark) after the bundle step and uploads
  them as the artifact `<bundle>-screenshots`; this is also the smoke
  test of the app in its runtime. A pull request takes each shot only
  once (phone, light; `release.py screenshots --quick`), which checks
  the start and every shot's actions in a quarter of the time; release
  pull requests (branch `release/…`), pushes and tags take all of them.
  A tag run fails if the metainfo lists a screenshot that was not taken.
- creates the GitHub Release of a tag with the metainfo `<release>` as
  its text and the screenshots as assets,
- adds a development `<release>` with the pending changelog fragments to
  the nightly app's metainfo.

The jobs check out phosh-toolkit's scripts at the commit of the
workflow file itself (`job.workflow_sha`, so the ref in `uses:` is the
only pin; any other `toolkit-ref` from a caller fails) and move them out
of the workspace, because a manifest's `type: dir` source copies the
workspace into the build. Details: [releases](releases.md).

Updates of the pinned sources come from the separate
[update-check workflow](dependency-updates.md). The build job has `timeout-minutes: 30` (input `build-timeout-minutes`; Nuntius, a large Rust app, needs about 30 minutes with a warm cache and sets 120); apt
runs with `DEBIAN_FRONTEND=noninteractive` passed through `sudo env` (sudo
drops exported variables) and `-o DPkg::Lock::Timeout=120`. Slow runner
mirrors happen: one run fetched 166 MB at 144 kB/s and took 19 minutes, so
a timeout fails such a run fast instead of letting it run for 6 hours.
Cross-building aarch64 locally under QEMU works
but is slow; prefer CI. The jobs run on the plain Ubuntu runners, not in
Flathub's build container ([decision](decisions/ci-build-environment.md)).

# Release channels

Two channels reach the phone through the
[shared app repository](app-repository.md), side by side as two apps
([decision](decisions/release-channels.md)):

| Channel | App | Fed by | Input |
|---|---|---|---|
| Stable | `<app id>`, e.g. "Cirro" | a pushed tag `v<version>` | `release: true` |
| Nightly | `<app id>.Devel`, e.g. "Cirro (Nightly)" | every push to the default branch | `nightly: true` |

Pull requests build only the stable variant and keep their artifacts;
nothing they build is published. A newer push to a pull request cancels
the builds of the older one (the older run's `Flatpak OK` turns red).

**Stable.** A pushed tag `v<version>` must name a commit of the default
branch; for any other commit *Precheck* fails and nothing is built or
released. This stops a tag on unreviewed code whose workflow files are
those of the app. It cannot stop a commit that changes the workflow files
as well, nor somebody who edits a GitHub Release by hand. The run then
builds the stable variant and checks that the newest `<release>` in the
installed metainfo has that version (`v0.2.0` needs `<release version="0.2.0">`). The job *Release
bundles* (`scripts/publish-release.sh`) then attaches the bundles, the
screenshots and the Flathub manifest to the GitHub Release of the tag. If
there is none, it creates it with the notes of the metainfo `<release>`
(GitHub's generated notes for an app without `release.toml`). A tag with
a suffix (`v1.0.0-rc.1`) becomes a pre-release with generated notes, which
phosh-apps does not publish. To release: bump the version, add the metainfo `<release>`,
merge, then `git tag v0.2.0 && git push origin v0.2.0` on that commit.

**Nightly.** A push to the default branch builds a second variant,
*Build nightly (<arch>)*. The workflow derives its manifest from the
stable one (`flatpak-builder --show-manifest`, written to
`nightly-manifest.json` next to it): the app id gets the suffix `.Devel`
and the app module (the last one) gets
`-Dprofile=development -Dbuild_label=<branch> · <commit>`, and the same
values go to the module's build environment as `PROFILE=development` and
`FLATPAK_BUILD_LABEL=<branch> · <commit>` (`build-options: env`). A meson
app defines both options and uses them for its app id, desktop file,
metainfo, icon and About dialog (GNOME convention; see
Cirro's `meson_options.txt`). The job *Publish nightly*
(`scripts/publish-nightly.sh`) attaches `<app id>.Devel-<arch>.flatpak`
and its source bundle to the pre-release `nightly`. It uploads them as
`<name>.flatpak.next`, which phosh-apps ignores, and only when all are
there does it delete each old bundle and rename the new one; then it
deletes assets the build no longer produces, and last it moves the tag to
the commit and changes the notes. So a failed upload leaves the previous
nightly as it was. A call that fails during the swap can still leave a
bundle missing or the tag behind: re-run the job, or the next push
repairs it. Publishing is serialized (concurrency
group `nightly-publish`, no `cancel-in-progress`, so a stale run cannot
cancel the current upload), and a run whose commit is no longer the
branch head publishes nothing, so two quick pushes cannot end with the
older build in the release.

**Apps without meson** (`buildsystem: simple`, e.g. a Python app).
`config-opts` mean nothing there, so the app uses the environment and
the app id instead; the stable manifest keeps working unchanged:

- Name the source files after the stable app id and install them under
  `${FLATPAK_ID}`, which is `<app id>.Devel` in the nightly build. When
  `${PROFILE:-}` is `development`, first `sed` the stable id to
  `$FLATPAK_ID` in the desktop file (`Icon=`) and the metainfo (the
  first `<id>` and the `<launchable>`) and append " (Nightly)" to their
  names, translated ones included. The files in
  the repository stay as they are, so `release.py devel` and the
  screenshots find them. Working example:
  [`examples/de.nexumia.PhoshDemo.yml`](../examples/de.nexumia.PhoshDemo.yml).
- At run time the app takes its id from `FLATPAK_ID` (Flatpak sets it in
  the sandbox; fall back to the stable id outside it) and calls itself
  the nightly app when the id ends in `.Devel`: `devel` style class on
  the window, label in the About dialog.
- The label does not exist at run time unless the build writes it: in
  the `development` branch install
  `${FLATPAK_DEST}/share/${FLATPAK_ID}/build-label` from
  `$FLATPAK_BUILD_LABEL` and let the app read that file if present.

Limits of the example's `sed` rewrite (POSIX `sh`, no bash needed):

- The first `<id>` must be the app id; `<provides>` and URLs keep the
  stable id.
- Every `<name>` outside a `<developer>` element gets " (Nightly)"; the
  `<developer>` start and end tags must be on their own lines.
- The `.desktop` file gets the suffix on `Name=` and `Name[xx]=`; `Icon=`
  and other mentions of the stable id are swapped.
- An app that needs more (several components, other elements) rewrites
  the files with a small script instead.

No pull request runs *Release bundles* or *Publish nightly*:
`tests/test_publish_release.py` and `tests/test_publish_nightly.py` run
their scripts against a stand-in for `gh`. The nightly build itself
cannot run on a pull request either, so the example's
build commands were checked by running them locally with and without
`PROFILE`; the first real nightly run is a push to the default branch of
an app using the pattern ([decision](decisions/release-channels.md)).

**One app of several in a repository** (input `tag-prefix`, default
`v`). A repository whose own releases use `v*` tags, or that holds
several apps, gives the app the prefix of its `release.toml`
([releases](releases.md#several-apps-in-one-repository)), e.g.
`tag-prefix: ludus-v`: the stable channel is then fed by tags
`ludus-v<version>` (the caller triggers on `tags: ['ludus-v*']`), the
version check and the release notes use the version after the prefix,
and the nightly app goes to the pre-release `ludus-nightly` (the prefix
without its `v`), which is where phosh-apps looks for an
`owner/repo ludus-v*` line. A version with a suffix
(`ludus-v1.0.0-rc.1`) is a pre-release; the `-` inside the prefix is
not.

The caller must grant `permissions: { contents: write }` to the job.
With `publish-repo` and the secret `PUBLISH_TOKEN`, *Notify the publish
repository* sends `repository_dispatch` `app-updated` after either
channel changed; without the token it logs a notice and the publish
repository's daily run picks the release up. See
[shared app repository](app-repository.md).

# Install on the phone

The normal way is GNOME Software through the
[shared app repository](app-repository.md), where the nightly app
shows every merged change. For testing a pull request before it is
merged:

1. Download the `<bundle>-aarch64` artifact from the workflow run (GitHub
   delivers it as a zip) and unzip it.
2. Copy it to the phone: `scp MyApp-aarch64.flatpak phone:`
3. On the phone:

   ```sh
   flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
   flatpak install --user ./MyApp-aarch64.flatpak
   flatpak run de.nexumia.MyApp
   ```

4. Updating: install the newer bundle the same way; `flatpak uninstall
   de.nexumia.MyApp` removes it.

[^flatpak-builder]: Flatpak documentation, flatpak-builder
[^flatpak-bundles]: Flatpak documentation, single-file bundles
