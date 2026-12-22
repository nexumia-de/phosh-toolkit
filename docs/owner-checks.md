---
type: Concept
title: Owner checks
description: What only the owner can do after the issue clean-up of 2026-11-22 - settings, accounts, tags, device and CI observations - as one checklist; the closed issues point here.
tags: [owner, checklist, planning]
generated: { by: claude-code/2.1.330, at: 2026-11-22T12:00:00Z }
---

# Why

On 2026-11-22 every open issue of this repository was closed: done,
decided, or reduced to a step that needs the owner's account, a
repository setting, a device or a failure that only shows up in CI.
Those steps are collected here instead of staying open as issues
([planning](planning.md)). Tick an item off by deleting it.

# Checklist

## Uploads to the server (issue 115)

The engine was checked against a test WebDAV server in the container
only ([uploads](uploads.md#verified-2026-12-22-cloud-container-python-313-libsoup-36)).
The server setup and the phone's Wi-Fi need the owner.

- [ ] Set up the upload folder on the server as in
  [uploads](uploads.md#server-setup-for-the-owner) (rclone recommended).
- [ ] After Nauta or Ephyra offers uploads (nexumia-de/nauta#118,
  nexumia-de/ephyra#74): enter the Upload Address, user name and
  password on the connection page and tap Test Upload Folder. It says
  "The upload folder is ready".
- [ ] Upload a large file (a film, or a long album) over Wi-Fi and turn
  Wi-Fi off half way. The upload waits without an error; when Wi-Fi is
  back it starts again and the file appears in the library after the
  server's scan, complete and only once.

## Download folder on a microSD card (issue 114)

The engine was checked on an exFAT image through FUSE only
([folders](folders.md#on-fat-and-exfat)); the phone's kernel driver
needs the phone and a card.

- [ ] After Nauta or Ephyra lets you choose a download folder
  (nexumia-de/nauta#117, nexumia-de/ephyra#72): put an exFAT microSD
  card into the phone, choose a folder on it as the download folder and
  download an album or an episode. The files show up on the card under
  readable names, with no `queue.json` beside them.
- [ ] Start a large download and take the card out while it runs. The
  app shows one banner that the download folder is not there; nothing
  is marked as failed.
- [ ] Put the card back and tap Resume (or reopen the app). The
  download goes on and the file plays. If anything else happens, open
  an issue with what the app showed.

## UI tests that hang in CI (issue 27)

Not reproduced outside GitHub's runners, so the cause is not known.

- [ ] When a UI test of Ephyra or Nauta times out in CI again (after the
  app pins the toolkit tag that has this change), open the failed run's
  log: `testing.run_until()` now prints the stack of every thread before
  its `TimeoutError`. Workers inside `Soup.Session.send` mean requests
  to the stopped test server fill the pool of
  `phosh_toolkit.tasks`; an idle pool means the answer was delivered to
  a window that is gone, or (before the toolkit tag with #99) that it
  waited behind redraws as an idle source. Open a new issue with that
  stack.

## Own location on the phone (issue 22)

`phosh_toolkit.location` is tested against a stand-in portal only.

- [ ] After Cirro (nexumia-de/cirro#49) or Vestigia uses the shared
  module: on the phone, tap "Show my location", allow the portal's
  dialog and see the position appear; refuse once and see the app's
  message instead of a hang.

## Rulesets and the new checks (issue 18)

- [ ] phosh-toolkit: after the pull request is merged, import
  `.github/rulesets/main.json` again (Settings → Rules → Rulesets →
  delete "protect main" → Import a ruleset). It now requires
  `validate`, `lib` and `flatpak / Flatpak OK`. Until then the old
  ruleset keeps working, because the build jobs kept their names. (phone 2026-12-01, read-only GitHub API: not done yet - the live ruleset still requires `validate`, `flatpak / REUSE compliance` and the two `flatpak / Build (…)` checks; owner-only)
- [ ] Each app: its ruleset still lists `flatpak / REUSE compliance`
  and the two `flatpak / Build (…)` checks, which goes on working. When
  an app's pull request switches its `.github/rulesets/main.json` to
  `flatpak / Flatpak OK`, import that file again.
- [ ] Apps call the workflows at `@main` today, so the Precheck job
  runs in every app from the merge on. Its metadata checks pass on all
  seven apps (run locally on 2026-11-22); actionlint on the apps'
  workflow files could not be run in the cloud session. If an app's
  Precheck fails on "Lint workflow files", the annotation names the
  file and line.

## Toolkit tag and pins (issue 19)

- [x] After the pull request is merged: Actions → *Tag release* → Run
  workflow with version `0.7.0`. The apps wait for this tag (location
  wrapper, libshumate modules, "What's New", workflow pins). (phone 2026-12-01, read-only GitHub API: tag `v0.7.0` exists, latest is `v0.9.1`)
- [x] Each app then switches its three workflow calls from `@main` to
  `@<commit of v0.7.0> # v0.7.0` in its own pull request (the app
  sessions do this; nothing to do here but merge). (phone 2026-12-01, read-only GitHub API: Cirro, Vestigia, Ephyra, Nauta and Domus pin `@1910057… # v0.8.1`, none uses `@main`)
- [x] First Dependabot run after a later toolkit tag: check that its
  pull request in an app changes the SHA and the `# v…` comment of the
  three `uses:` lines. Not verified here; Dependabot's documentation
  host was not reachable from the cloud session. (phone 2026-12-01: nexumia-de/domus#78 by Dependabot changed the SHA and the comment of all three `uses:` lines, `v0.6.0` → `v0.8.1`)

## Pre-commit hooks (issue 20)

- [ ] On your own machine, once per repository that has a
  `.pre-commit-config.yaml` (this one now; each app after its adoption
  pull request): run the toolkit's `setup.sh` from that repository, or
  `pre-commit install`. Cloud sessions do it through `setup.sh`.

## Support for development (issue 11)

Done in the repositories: the rule, the skeleton and
[support](support.md) with the [decision](decisions/support-platforms.md);
every app links `https://liberapay.com/suitably`. What needs the
owner's accounts or identity:

- [ ] Open Collective `nexumia`: un-archive it and apply to a fiscal
  host (Settings → Fiscal Host; Open Source Collective first, Open
  Collective Europe as fallback). Their acceptance rules, also for
  mostly AI-written projects, are not verified. When it is live, tell
  an agent: the link order in [support](support.md) and in the apps
  changes then.
- [ ] Optional: PayPal as a second processor on Liberapay (Stripe has
  closed accounts linked to Liberapay before).
- [ ] Further platforms (Ko-fi, GitHub Sponsors, Polar, …) only if you
  want them: create the account, then have an agent verify its fees on
  the platform's own pricing page and add it to
  [support](support.md) and `FUNDING.yml`. None is built in advance.
- [ ] Tax and legal: ask a tax advisor whether the payments are
  business income and whether the Kleinunternehmerregelung applies;
  check whether a page of your own that asks for support needs an
  Impressum. Not legal advice; nothing in the repositories depends on
  the answer.

Not planned: an own support page with a hand-written monthly ledger.
One link per app goes to the platform, whose public income display
(Liberapay) or ledger (Open Collective) is the transparency; you ruled
the manual ledger out on 2026-10-25 as too much work.

