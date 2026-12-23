---
type: Playbook
title: Installing apt packages in CI
description: One script and composite action install apt packages on runners with a lock timeout and download retries; every workflow uses it instead of its own apt-get lines.
tags: [ci, apt, github-actions, retries]
generated: { by: claude-code/2.1.318, at: 2026-12-17T09:00:00Z }
sources:
  - id: issue84
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/84
    title: CI, one shared apt install step with retries for all app workflows
---

# Why

Package mirrors fail now and then. Every app's `tests.yml` repeated the
same `apt-get` block, and each copy needed its own retry option. The
settings (`DEBIAN_FRONTEND=noninteractive`, `DPkg::Lock::Timeout=120`,
`Acquire::Retries=5`, `update`, then `install --no-install-recommends`)
now live in one place: [`scripts/apt-install.sh`](../scripts/apt-install.sh)
[^issue84]. It installs only what is missing, does nothing when
everything is there, and needs no `sudo` as root, so
[`scripts/check.sh`](check-command.md) calls it on every run, also in a
container job.

# Use

In an app workflow, call the composite action, pinned like every action
([dependency updates](dependency-updates.md)):

```yaml
- uses: nexumia-de/phosh-toolkit/.github/actions/apt-install@<commit of the tag> # v0.x.y
  with:
    packages: python3-pytest xvfb
```

Inside phosh-toolkit's reusable workflows the script is called from the
checked-out toolkit (`.phosh-toolkit/scripts/apt-install.sh <packages>`),
so the caller's pin decides its version. A workflow that needs apt
packages and has no toolkit checkout adds one for `job.workflow_sha`
(see `update-check.yml`).

# Adoption

Done in this repository: `flatpak.yml`, `selftest.yml`,
`update-check.yml`. Apps replace their `apt=(...)` blocks with the action
after the next toolkit tag; quest-arc `ci.yml` and phosh-apps
`publish.yml` move straight to it. android_translation_layer is upstream
sync only and stays out (owner, 2026-12-04).
