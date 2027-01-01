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
    resource: https://github.com/GNOME/libshumate/blob/1.7.1/COPYING
    title: libshumate 1.7.1, COPYING, the license field of meson.build and NEWS (GitHub mirror, read 2026-12-22)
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
| `libshumate` | 1.7.1 | LGPL-2.1-or-later[^libshumate] | `flatpak/libshumate.yml` | GNOME checker, stable only |
| `protobuf-c` | 1.5.2 | BSD-2-Clause[^protobuf-c] | nested in `flatpak/libshumate.yml` | GitHub releases (JSON checker) |

Both are compatible with the apps' AGPL-3.0-or-later and the toolkit's
GPL-3.0-or-later. libshumate is LGPL: the Flatpak workflow publishes the
source bundle next to every app bundle. protobuf-c is built without
`protoc` (`--disable-protoc`); libshumate only needs the C runtime
library for vector tiles.

The versions are kept current by `.github/workflows/updates.yml` here
([dependency updates](dependency-updates.md)); apps get them with the
toolkit version their submodule points to.

libshumate before 1.7.1 can leave a map without tiles until it is moved:
the tick callback for the second look at a new layer is removed although
the layer still defers loading (nexumia-de/phosh-toolkit#144, fixed
upstream in 1.7.1[^libshumate]). Apps that also run with a
distribution's libshumate (tests, 1.2 beta on Ubuntu 24.04) still have
the bug there; Taberna's `src/taberna/map/tile_loading.py` works
around it.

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
| pytest 8.4.2 with pluggy 1.7.0, iniconfig 2.3.1, packaging 26.4, Pygments 2.21.1 | `scripts/runtime-test/requirements.txt` | MIT (pytest, pluggy, iniconfig), Apache-2.0 OR BSD-2-Clause (packaging), BSD-2-Clause (Pygments); from the `License` fields and licence files of the wheels, read 2027-01-01 | `scripts/test-in-runtime.sh` ([tests in the runtime](runtime-tests.md)); Dependabot (`pip`) |

[^libshumate]: libshumate 1.7.1, COPYING, meson.build and NEWS
[^protobuf-c]: protobuf-c 1.5.2, LICENSE
[^fedc]: flatpak-external-data-checker, LICENSE and source headers
[^pyyaml]: PyYAML, LICENSE
