---
type: Playbook
title: Shared app repository
description: How all apps are published as one signed Flatpak repository on GitHub Pages (nexumia-de/phosh-apps) so GNOME Software on the phone installs and updates them.
resource: https://github.com/nexumia-de/phosh-apps
tags: [flatpak, distribution, repository, gnome-software, pages, ci]
generated: { by: claude-code/2.1.310, at: 2026-10-25T16:00:00Z }
sources:
  - id: flatpak-hosting
    resource: https://docs.flatpak.org/en/latest/hosting-a-repository.html
    title: Flatpak documentation, hosting a repository
  - id: flatpak-repo-files
    resource: https://docs.flatpak.org/en/latest/repositories.html
    title: Flatpak documentation, repositories (.flatpakrepo and .flatpakref)
---

# Goal

Every app stays in its own repository
([one repository per app](decisions/one-repo-per-app.md)), but the phone
adds **one** Flatpak remote and then installs and updates all apps from
GNOME Software. Why not Flathub: [decision](decisions/own-flatpak-repo.md).

# Pieces

```
app repo (tag v*, push to main)            nexumia-de/phosh-apps
  flatpak.yml (toolkit, release + nightly)   apps.txt
   ├─ build x86_64 + aarch64 bundles         publish.yml (dispatch / daily / manual)
   ├─ release v<version>, "nightly" ◄── gh release download ── scripts/build-site.sh
   └─ repository_dispatch "app-updated" ──►     import + sign + build-update-repo
                                               ─► GitHub Pages
                                                  https://flatpak.nexumia.de/
```

1. **App repository**: the reusable [Flatpak workflow](flatpak-workflow.md)
   attaches `<bundle>-<arch>.flatpak` and the source bundle
   `<bundle>-sources-<arch>.flatpak` to GitHub Releases (release assets
   do not expire, unlike workflow artifacts), one per
   [release channel](flatpak-workflow.md#release-channels): with
   `release: true` a tag `v<version>` gets its own release (stable app),
   with `nightly: true` every push to `main` replaces the assets of the
   pre-release `nightly` (app `<app id>.Devel`). Assets the nightly build
   no longer produces (e.g. after an app id rename) are deleted, so the
   old app does not stay in the shared repository. With `publish-repo` and a `PUBLISH_TOKEN`
   secret it then sends `repository_dispatch` `app-updated`.
2. **phosh-apps**: `scripts/build-site.sh` downloads, for every
   line `owner/repo <app id>` in `apps.txt`, the bundles of its newest non-pre-release
   release (stable) and of the pre-release
   `nightly` if it exists, creates a fresh ostree repository,
   `flatpak build-import-bundle --gpg-sign` for each bundle (the source
   bundles become `runtime/<app id>.Sources` refs, published like on
   Flathub; see [licensing](licensing.md)), and
   `flatpak build-update-repo --gpg-sign` (summary and AppStream
   branches with icons, which GNOME Software reads).[^flatpak-hosting]
   It writes `nexumia.flatpakrepo`, one `<app-id>.flatpakref` per app
   (with `RuntimeRepo` = Flathub, so the GNOME runtime comes from there)
   and an `index.html`.[^flatpak-repo-files] The workflow deploys the
   result to Pages. An app without a usable release stays as the
   published site has it, so it never silently vanishes, and the other
   apps are published ([below](#an-app-without-a-usable-release)).
3. **Address**: Pages serves the site under the custom domain
   `flatpak.nexumia.de` (DNS `CNAME` to the owner's `github.io`), so the
   remote URL survives moving the code
   ([decision](decisions/domain-names.md)). The workflow reads the URL
   from `actions/configure-pages`, which returns the custom domain once
   it is set in the Pages settings.
4. **Signing**: one GPG key, secret `FLATPAK_GPG_KEY` in phosh-apps; the
   public key is embedded in the `.flatpakrepo`/`.flatpakref` files.

# Contract

What the two sides agree on. The app side is the Flatpak workflow
(`.github/workflows/flatpak.yml`, jobs *Release bundles*, *Publish
nightly* and *Notify the publish repository*), the other side is
`scripts/build-site.sh` in phosh-apps. A change to one line here is a
change in both repositories. The side that reads is pinned by
phosh-apps' tests (`tests/test-fetch.sh`, `tests/test-site.sh`,
`tests/test-keep-published.sh`) against recorded releases and made-up
bundles; its pull request check downloads real releases only for new or
changed lines of `apps.txt`. What *unusable* leads to is in
[the next section](#an-app-without-a-usable-release).

| What | Apps write | phosh-apps reads |
|---|---|---|
| Stable release | a GitHub release for the tag `<tag-prefix><version>` (default prefix `v`), not a draft, not a pre-release | GitHub's "latest release" of the repository; for a line `owner/repo <app id> <prefix>v*` the newest release by publication date whose tag matches and that is neither draft nor pre-release |
| Release candidate | a version with a suffix (`v1.0.0-rc.1`) is a pre-release | never published |
| Nightly | the pre-release `nightly`, or `<prefix>nightly` with a tag prefix `<prefix>v` (`emptio-v`: `emptio-nightly`); its assets are replaced by every push to the default branch once all new ones are uploaded (as `*.flatpak.next`), stale ones deleted | the release with that tag; missing (GitHub's 404) is not an error, there is then no nightly app; any other failure to read it makes it unusable |
| Bundles | assets whose name ends in `.flatpak`: the app and its sources for x86_64 and aarch64; the nightly app has the id `<app id>.Devel` | every `*.flatpak` asset of the release; other assets (screenshots, the Flathub manifest, `*.flatpak.next`) are ignored |
| Complete | the job *Release bundles* attaches the bundles of both architectures when it creates the release | a stable release is unusable for each of x86_64 and aarch64 that it has no stable app for (not `.Devel`, not only sources) |
| App id | a stable release carries `<app id>` and `<app id>.Sources`, a nightly release `<app id>.Devel` and `<app id>.Devel.Sources`, nothing else | the run stops on a bundle with any other ref and publishes nothing: the line in `apps.txt` names the one app its repository may publish, so nobody can ship an update of another repository's app; an app id that changes needs its line changed |
| Nightly complete | the nightly release has both architectures; the swap to new files is one by one, so one can be missing for a moment or after a failed call | unusable for each architecture that is missing, for both when it is empty |
| Digest | GitHub computes an asset's `digest` at the upload | a download that fails or does not match it makes the whole release unusable |
| Branch | the workflow sets no branch, so the bundles have Flatpak's default `master` | `--default-branch=master`, `Branch=master` in the `.flatpakref` |
| Notice | `repository_dispatch` with type `app-updated` and `client_payload.repository` (needs `PUBLISH_TOKEN`) | the event type starts a run; the payload is not read, every run rebuilds the whole repository from `apps.txt` |

A line `owner/repo <app id> <tag>` in `apps.txt` is outside it: the
bundles of that one release, for a repository that does not use the
workflow. They too may carry only `<app id>` and `<app id>.Sources`; the
release is unusable when it is missing or brings no app at all.

## An app without a usable release

One app's broken release does not hold up the others. The publishing run
takes what is missing, per architecture and with its sources, unchanged
from the published site, so phones see no update
([decision in phosh-apps](https://github.com/nexumia-de/phosh-apps/blob/main/docs/decisions/keep-published-apps.md)):

| What is wrong | Published | Run |
|---|---|---|
| Nightly release unusable | the published nightly app stays | green, with a warning |
| Stable release or release `<tag>` missing or unusable | the published app stays | red **after** the deployment (job *Every app has a usable release*) |
| One of these, and the site does not have the app either | the other apps, without this one | as above |
| A bundle with another line's app | nothing, the site stays as it is | red |
| An app is missing and the site gives no clear answer about it, or its copy is not signed with our key | nothing, the site stays as it is | red |

`tests/test-keep-published.sh` in phosh-apps pins what is published in
each of these cases; that the run ends red after the deployment is in
`publish.yml` and has no test. A new line in `apps.txt` is checked
strictly: the pull request that adds it fails without a usable stable
release.

# Facts verified (2026-10-24, locally, flatpak 1.14 on Ubuntu 24.04)

- `build-import-bundle` keeps the bundle's commit id, so rebuilding the
  repository from scratch with an unchanged bundle is not an update on
  the client (`flatpak update` → "Nothing to do").
- `build-update-repo` creates `appstream/<arch>` and `appstream2/<arch>`
  with 64 and 128 px icons from the app's SVG; it needs the gdk-pixbuf
  SVG loader (`librsvg2-common`) like `appstreamcli compose`.
- An ed25519 signing key works for `remote-add` with `GPGKey=` and for
  `flatpak install --from <url>.flatpakref`.
- `build-import-bundle` prints GLib/OSTree `CRITICAL` warnings about a
  missing remote name but exits 0 and imports correctly.

# Add an app

1. App workflow:

   ```yaml
   jobs:
     flatpak:
       permissions:
         contents: write
       uses: nexumia-de/phosh-toolkit/.github/workflows/flatpak.yml@<commit of the tag> # v0.7.0
       with:
         manifest: de.nexumia.MyApp.yml
         release: true
         nightly: true
         publish-repo: nexumia-de/phosh-apps
       secrets:
         PUBLISH_TOKEN: ${{ secrets.PUBLISH_TOKEN }}
   ```

   Trigger it on `push` to `main` and on tags `v*` (see the
   [Flatpak workflow](flatpak-workflow.md#release-channels)); with
   `nightly: true` the app's meson needs the options `profile` and
   `build_label`; an app without meson reads `PROFILE`, `FLATPAK_ID` and
   `FLATPAK_BUILD_LABEL` instead ([apps without
   meson](flatpak-workflow.md#release-channels)).
2. Push the first tag `v<version>`, then add `owner/repo <app id>` to `apps.txt`
   in phosh-apps. In this order: the pull request's check there fails for
   a new line whose app has no stable release for both architectures. If
   a release goes missing later, the app
   [stays as it is published](#an-app-without-a-usable-release).

# On the phone

Open the Pages site and tap an app (GNOME Software handles the
`.flatpakref`), or add the remote once:

```sh
flatpak remote-add --user --if-not-exists nexumia https://flatpak.nexumia.de/nexumia.flatpakrepo
```

GNOME Software lists the stable app ("Cirro") and the nightly app
("Cirro (Nightly)") separately; they install side by side. Single
bundles from CI still work for testing a pull request; see the
[Flatpak workflow](flatpak-workflow.md). Going back to a previous
version: [roll back an app](rollback.md).

[^flatpak-hosting]: Flatpak documentation, hosting a repository
[^flatpak-repo-files]: Flatpak documentation, repositories
