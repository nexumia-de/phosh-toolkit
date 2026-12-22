---
type: Concept
title: Dependencies of the shared Flatpak modules and the tools
description: Inventory of the modules phosh-toolkit ships for app manifests (flatpak/) with version, licence and how they are kept current; the demo app builds them in the self-test.
tags: [dependencies, licences, flatpak, libshumate]
resource: ../flatpak/
generated: { by: claude-code/2.1.330, at: 2026-11-22T12:00:00Z }
sources:
  - id: protobuf-c
    resource: https://github.com/protobuf-c/protobuf-c/blob/v1.5.2/LICENSE
    title: protobuf-c 1.5.2, LICENSE (read 2026-11-22)
  - id: libshumate
    resource: https://github.com/GNOME/libshumate/blob/1.7.0/COPYING
    title: libshumate 1.7.0, COPYING and the license field of meson.build (GitHub mirror, read 2026-11-22)
  - id: defer-fix
    resource: https://github.com/GNOME/libshumate/commit/7def0187363d865dcf81a93ccb0a9b0643bb97c3
    title: libshumate commit 7def018, "map-layer: Don't remove the source when already deferring" (GitHub mirror, read 2026-12-22)
  - id: fedc
    resource: https://github.com/flathub-infra/flatpak-external-data-checker/blob/master/LICENSE
    title: flatpak-external-data-checker, LICENSE (GPL-2.0) and the "or any later version" header of src/main.py (read 2026-12-22)
  - id: pyyaml
    resource: https://github.com/yaml/pyyaml/blob/main/LICENSE
    title: PyYAML, LICENSE (MIT, read 2026-12-22)
---

# Modules

The modules in `flatpak/` that apps list in their manifests
([toolkit usage](toolkit-usage.md#3d-shared-flatpak-modules)). The demo
manifest `examples/de.nexumia.PhoshDemo.yml` includes them, so the
self-test builds them and the Flatpak workflow checks this inventory and
their licence files ([licensing](licensing.md)).

| Module | Version | Licence | File | Updates |
|---|---|---|---|---|
| `libshumate` | 1.7.0 | LGPL-2.1-or-later[^libshumate] | `flatpak/libshumate.yml` | GNOME checker, stable only |
| `protobuf-c` | 1.5.2 | BSD-2-Clause[^protobuf-c] | nested in `flatpak/libshumate.yml` | GitHub releases (JSON checker) |

Both are compatible with the apps' AGPL-3.0-or-later and the toolkit's
GPL-3.0-or-later. libshumate is LGPL: the Flatpak workflow publishes the
source bundle next to every app bundle. protobuf-c is built without
`protoc` (`--disable-protoc`); libshumate only needs the C runtime
library for vector tiles.

The versions are kept current by `.github/workflows/updates.yml` here
([dependency updates](dependency-updates.md)); apps get them with the
toolkit version their submodule points to.

## Patches

| Module | Patch | Why | Drop it |
|---|---|---|---|
| `libshumate` 1.7.0 | upstream's commit `7def018` (2026-11-01, unchanged)[^defer-fix] | a map could stay without tiles until it was moved | with the first release that contains the commit (1.7.0 is the newest on 2026-12-22 and does not) |

**What it fixes** (nexumia-de/phosh-toolkit#144). While the map moves
fast, and at the first look at a new map layer, `should_defer()` in
`shumate-map-layer.c` puts off loading tiles, and a tick callback looks
again. When that callback saw the frame time of the first look, it was
removed although the layer was still deferring, and nothing asked for
the tiles any more. With the patch it stays until the layer no longer
defers.

**Measured** with a small C program that starts a `ShumateSimpleMap`
with a counting tile source (1.7.0 built with GTK 4.14, Xvfb, x86_64;
not on a phone):

| | 1.7.0 | 1.7.0 with the patch |
|---|---|---|
| second look forced to the frame time of the first | 20 of 20 maps without tiles | 0 of 20 |
| real frame times, start timing varied | 24 of 490 | 0 of 490 |

A map at rest stops looking in both, so the callback does not keep the
frame clock running.

**How it is applied**: as a `type: inline` source and a `type: shell`
command in the module file, not as `type: patch`. `flatpak-builder
--show-manifest` writes a patch's path as it stands in the included file
(checked with 1.4.2), so the nightly manifest and the Flathub manifest,
which are made from its output, would look for it in the app's folder.

**On an update** the build stops at `patch` once the source contains the
fix: remove both sources, their comment and the row above in the update
pull request.

Apps that also run with a distribution's libshumate (tests, 1.2 beta on
Ubuntu 24.04) still have the bug there; Taberna's
`src/taberna/map/tile_loading.py` works around it.

# Development and CI tools

Not shipped with any app.

| Tool | Version | Licence | Used by |
|---|---|---|---|
| pre-commit | Ubuntu 24.04 package (3.6.2) | MIT | `setup.sh`, the validate job |
| fsfe/reuse-tool (pre-commit hook `reuse`) | 6.3.0, commit `ea739bf` | GPL-3.0-or-later and others (REUSE-annotated) | `.pre-commit-config.yaml`, `examples/.pre-commit-config.yaml` |
| raven-actions/actionlint (action) | 2.2.0, commit `3d39aea` | MIT (its `LICENSE`) | Precheck job of the Flatpak workflow |
| actionlint | 1.7.12 | MIT | downloaded by that action |
| flatpak-external-data-checker (container image) | digest `6f8c8ec…` of `latest`, 2026-12-22 | GPL-2.0-or-later[^fedc] | `.github/actions/external-data-checker/Dockerfile`, the `check` job of `update-check.yml`, the validate job |
| PyYAML | Ubuntu 24.04 package `python3-yaml` | MIT[^pyyaml] | `scripts/check_update.py` in the `publish` job of `update-check.yml` |

[^libshumate]: libshumate 1.7.0, COPYING and meson.build
[^defer-fix]: libshumate commit 7def018
[^protobuf-c]: protobuf-c 1.5.2, LICENSE
[^fedc]: flatpak-external-data-checker, LICENSE and source headers
[^pyyaml]: PyYAML, LICENSE
