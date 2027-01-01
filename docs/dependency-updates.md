---
type: Playbook
title: Dependency updates
description: How every pinned version (Flatpak modules, GNOME runtime, GitHub Actions) is kept current through automated pull requests and issues.
tags: [dependencies, updates, flatpak, ci, dependabot]
generated: { by: claude-code/2.1.310, at: 2026-10-25T12:00:00Z }
sources:
  - id: fedc
    resource: https://github.com/flathub-infra/flatpak-external-data-checker
    title: flatpak-external-data-checker README
  - id: gh-hardening
    resource: https://docs.github.com/en/actions/security-for-github-actions/security-guides/security-hardening-for-github-actions#using-third-party-actions
    title: GitHub Docs, security hardening for GitHub Actions (pin actions to a full-length commit SHA)
  - id: dependabot
    resource: https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference
    title: Dependabot options reference, `cooldown` (read 2027-01-01 for nexumia-de/cirro#217)
  - id: cirro-run
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/317
    title: Log of Cirro's Dependabot run of 2026-12-27, quoted in issue 317
---

# Principle

Versions are **pinned exactly** (Flatpak sources need a checksum anyway)
and **updated by bots through pull requests**, which CI builds before
anyone merges them. Nothing floats on "latest": a build is reproducible,
and an update is one reviewable change. Why:
[decision](decisions/pinned-dependencies.md).

# What updates what

| Pinned thing | Tool | Result |
|---|---|---|
| Flatpak module sources (tarballs, wheels, files) | flatpak-external-data-checker in the reusable [update-check workflow](../.github/workflows/update-check.yml), weekly | one pull request with new URLs and checksums, or an issue that asks for it ([when](#without-the-permission-to-open-pull-requests)) |
| The toolkit's shared modules (`flatpak/`, [inventory](dependencies.md)) | the same checker, run here by `.github/workflows/updates.yml` on the demo manifest that includes them | one pull request in phosh-toolkit; apps get the versions with the next toolkit tag |
| `runtime-version` (GNOME runtime) | same workflow, job `runtime` | an issue "GNOME runtime N is available" |
| GitHub Actions, pinned to the commit of an exact release (`actions/checkout@3d3c42e… # v7.0.1`) | Dependabot, `.github/dependabot.yml` in every repository, weekly; it updates the SHA and the version comment together | one grouped pull request |
| Playwright for screenshots (`scripts/package.json` and its `package-lock.json` in phosh-toolkit) | Dependabot (`npm`, directory `/scripts`), weekly | a pull request |
| pytest for the tests in the runtime (`scripts/runtime-test/requirements.txt`, with hashes) | Dependabot (`pip`), weekly, in phosh-toolkit | a pull request |
| The toolkit's reusable workflows, pinned to the commit of a toolkit tag (`…/flatpak.yml@<sha> # v0.7.0`, [decision](decisions/toolkit-version-pins.md)) | Dependabot `github-actions`, as for other actions | one grouped pull request; the app's CI runs with the new toolkit version; needs the [exception from the waiting time](#dependabots-waiting-time) |
| The flatpak-external-data-checker image, pinned by digest ([below](#the-checker-image)) | Dependabot (`docker`), weekly, in phosh-toolkit; apps get it with the next toolkit tag | a pull request |
| Check-only tool: Flathub's linter (`org.flatpak.Builder`, branch `stable`) | not pinned, see below | – |

A tag like `@v7` can be moved to other code by whoever controls the
action; a commit SHA cannot, so a compromised or rewritten tag does not
reach the CI (GitHub's hardening guide recommends full-length SHAs[^gh-hardening]).
The version comment tells readers and Dependabot which release the SHA
is; keep it when editing a `uses:` line.

Flathub's linter floats on purpose: it produces no shipped artifact,
Flathub updates it for new runtime and metadata rules, and no bot can
propose updates for a Flathub app commit, so a pin would silently go
stale. If a new linter rule fails CI, fix the finding or add a
documented exception (see the
[Flatpak workflow](flatpak-workflow.md#flathub-linter)).

# Dependabot's waiting time

Dependabot skips a release younger than three days, also when
`dependabot.yml` has no `cooldown`.[^dependabot] Third-party actions
keep that wait: it leaves time for a bad release to be noticed. The
toolkit is our own and gets tags more often than that, so at a weekly
run the newest tag can be too young, and the app waits another week: on
2026-12-27 Cirro's run skipped `v0.27.0` ("Days since release : 2
(cooldown days 3)").[^cirro-run] Every repository that calls the
toolkit's workflows therefore excludes the toolkit, and only the toolkit,
from the waiting time ([step 2](#setting-up-an-app)).

The run stays weekly, so a pin can still be up to a week behind: a daily
run would mean a Flatpak build in every app for nearly every toolkit tag.
Move the pins by hand for a fix that is needed sooner.

Not verified yet: a Dependabot run with the exception. Cirro has it since
2027-01-01; its first run on or after 2027-01-03 shows whether a fresh
toolkit tag is proposed.

# The checker image

The checker is not check-only: it decides what goes into an update pull
request. Its image is pinned by digest in
[its Dockerfile](../.github/actions/external-data-checker/Dockerfile),
which is a Dockerfile (not a `docker://` step) so that Dependabot can
update it. To bump the digest by hand, take `docker-content-digest` of

```sh
curl -sSI -H "Authorization: Bearer $(curl -sS 'https://ghcr.io/token?scope=repository:flathub-infra/flatpak-external-data-checker:pull' | jq -r .token)" -H 'Accept: application/vnd.oci.image.index.v1+json' https://ghcr.io/v2/flathub-infra/flatpak-external-data-checker/manifests/latest
```

and put it, with the date, into the Dockerfile. Apps use the new image
once they pin a toolkit tag that contains it.

The checker never sees a write token: the job that runs it can only read
the repository and commits locally; a second job pushes that commit and
opens the pull request
([`publish-update.sh`](../scripts/publish-update.sh)). It refuses
anything but edits to the manifest, the files it includes and its
AppStream file, and submodule pins
([`check_update.py`](../scripts/check_update.py)). The content of the update (URLs,
checksums, versions) is still the checker's word and needs review.

# x-checker-data per source type

The checker reads `x-checker-data` on each source.[^fedc] Patterns used
in the apps:

```yaml
# GNOME tarball (download.gnome.org)
x-checker-data:
  type: gnome
  name: libshumate
  stable-only: true

# GitHub release asset
x-checker-data:
  type: json
  url: https://api.github.com/repos/protobuf-c/protobuf-c/releases/latest
  version-query: .tag_name | sub("^v"; "")
  url-query: .assets[] | select(.name == "protobuf-c-" + $version + ".tar.gz") | .browser_download_url

# Binary wheel from PyPI, one source per arch. Flathub does not accept
# compiled wheels (docs/flathub.md); prefer the sdist with type pypi. The checker's own "pypi"
# type only handles noarch wheels, so query PyPI's JSON API instead.
x-checker-data:
  type: json
  url: https://pypi.org/pypi/numpy/json
  version-query: .info.version
  url-query: '[.urls[] | select(.packagetype == "bdist_wheel" and (.filename | test("-cp314-cp314-manylinux[^-]*_x86_64\\.whl$")))] | first | .url'
```

The wheel tag (`cp314`) is the runtime's Python. When a runtime update
changes Python, update the tags together with `runtime-version`.

Sources that only make sense together with another one (for example a
licence file for a library a wheel bundles) get no checker; note in a
comment which source they follow.

# Setting up an app

1. `.github/workflows/update-check.yml` calling the toolkit workflow
   (usage block at the top of the
   [workflow](../.github/workflows/update-check.yml)).
2. `.github/dependabot.yml` with the `github-actions` ecosystem. Its
   `cooldown` lets new toolkit tags through at once
   ([why](#dependabots-waiting-time)):

   ```yaml
   version: 2
   updates:
     - package-ecosystem: github-actions
       directory: /
       schedule:
         interval: weekly
       groups:
         actions:
           patterns: ['*']
       cooldown:
         default-days: 3
         exclude: ['nexumia-de/phosh-toolkit/*']
   ```
3. `x-checker-data` on every source of the manifest.
4. Recommended: repository settings → Actions → General → *Allow GitHub
   Actions to create and approve pull requests*. Without it and without
   step 5 the update arrives as an [issue](#without-the-permission-to-open-pull-requests).
5. Optional but recommended: a fine-grained token as secret
   `UPDATE_TOKEN` (repository access: the app; permissions: contents and
   pull requests read/write). Pull requests opened with the
   default `GITHUB_TOKEN` do not trigger CI, so without the token start
   the build by hand (*Run workflow* on the Flatpak workflow for the
   update branch).

Run the checker locally (read-only) to test new `x-checker-data`:

```sh
flatpak run --filesystem="$PWD" org.flathub.flatpak-external-data-checker "$PWD/de.nexumia.MyApp.yml"
```

## Without the permission to open pull requests

GitHub answers "GitHub Actions is not permitted to create or approve pull
requests" when step 4 is off and there is no `UPDATE_TOKEN`. The workflow
then opens the issue "Open the update pull request: …", which names the
pushed branch, and the run stays green with a warning. Whoever takes the
issue opens the pull request from that branch; CI runs on it. There is
one such issue per base branch and manifest: a newer update rewrites the
open one, and one a maintainer closed is not repeated for the same
content. Any other refusal still fails the run. Why:
[decision](decisions/update-issue-fallback.md).

# Reviewing an update pull request

- CI green (build on both arches, licence checks).
- New major versions: read the upstream changelog.
- A licence change shows up in CI only if the licence files disappear;
  compare the module's licence with the app's `docs/dependencies.md` and
  update the entry (see [licensing](licensing.md)).

[^fedc]: flatpak-external-data-checker README
[^dependabot]: Dependabot options reference, `cooldown`
[^cirro-run]: Log of Cirro's Dependabot run of 2026-12-27, quoted in issue 317
[^gh-hardening]: GitHub Docs, security hardening for GitHub Actions
