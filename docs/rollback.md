---
type: Playbook
title: Roll back an app
description: How the owner goes back to the previous version of an app installed from the nexumia Flatpak repository, on the phone and for the repository.
resource: https://github.com/nexumia-de/phosh-apps
tags: [flatpak, rollback, phone, releases]
generated: { by: claude-code/2.1.358, at: 2027-01-01T00:00:00Z }
sources:
  - id: build-site
    resource: https://github.com/nexumia-de/phosh-apps/blob/main/scripts/build-site.sh
    title: phosh-apps, scripts/build-site.sh, read 2027-01-01
---

The nexumia repository keeps no history: every publish builds it anew
(`ostree init`) from each app's newest release,[^build-site] so there is
no older commit for `flatpak update` to go back to. The previous version
is what the app's previous GitHub release holds. phosh-apps is about to
keep one previous version of each stable app; once phosh-apps documents
`docs/rollback.md`
(`github.com/nexumia-de/phosh-apps/blob/main/docs/rollback.md`), follow
that page instead.

There are two ways. **A** takes the bad release out of the repository and
installs from it again: simpler, everyone is protected, and updates keep
arriving. **B** changes only the phone, without publishing anything.

The examples use Cirro. Replace the app id, the repository name and the
version `1.2.3` (the previous one). The phone is aarch64. Only stable
apps can go back. The nightly app (`.Devel`) has one release that every
push replaces.

# First, on the phone

Look up the installed version, and whether the column *installation*
says `user` or `system`. With `system`, write `--system` for `--user`
below.

```sh
flatpak list --app --columns=application,version,installation,origin
```

Close the app and keep a copy of its data. Uninstalling keeps the data
too (never add `--delete-data`), but an older version may fail to read
data that the newer one has converted; the copy is of that newer data.

```sh
cp -a ~/.var/app/de.nexumia.Cirro ~/de.nexumia.Cirro-backup
```

# A. Take the bad version out and install again

In the browser:

1. The app's repository → *Releases* → the bad release → edit (pencil) →
   tick *Set as a pre-release* → *Update release*.
2. **Check which release is *Latest* now** (the badge on the releases
   page, or `github.com/nexumia-de/<repository>/releases/latest`). It
   must be the previous version: phosh-apps publishes whatever GitHub
   calls latest, which can be any other full release. For an app of a
   repository with several (Domus), it is instead the newest full
   release with the app's tag prefix. Without any other full release
   this way does not work: phosh-apps then keeps the app
   [as it is published](app-repository.md#an-app-without-a-usable-release),
   the bad version, and the run ends red.
3. nexumia-de/phosh-apps → *Actions* → *Publish* → *Run workflow*.

**Nuntius** has a full release `rolling` whose tag points at the same
commit as `v0.5.2`: with `v0.5.2` marked as a pre-release, *Latest* would
be `rolling`, so the bad version would be published again. Delete the
`rolling` release and its tag first (*Releases* → `rolling` → delete;
*Tags* → `rolling` → delete). Only the owner can; removing the workflow
job that made it does not remove the release.

A phone that has the bad version stays on it: `flatpak update` refuses
the older one ("Update is older than current version"). Uninstall and
install again:

```sh
flatpak uninstall --user de.nexumia.Cirro
```

```sh
flatpak install --user nexumia de.nexumia.Cirro
```

Updates keep coming from nexumia. The fix is a new, higher version,
never the same tag again.

# B. Only the phone: the previous bundle

Download the previous bundle. The release page
(`github.com/nexumia-de/<repository>/releases`) shows the exact tag and
file name; an app of Domus has tags such as `emptio-v1.2.3`.

```sh
curl -fLO https://github.com/nexumia-de/cirro/releases/download/v1.2.3/de.nexumia.Cirro-aarch64.flatpak
```

Uninstall first. A bundle installed over the app keeps the origin
`nexumia`, and the next update brings the bad version back.

```sh
flatpak uninstall --user de.nexumia.Cirro
```

```sh
flatpak install --user ./de.nexumia.Cirro-aarch64.flatpak
```

The bundle gets an origin of its own, so nexumia offers no update for it
and `flatpak mask` is not needed. Once a fixed version is published,
return to updates:

```sh
flatpak uninstall --user de.nexumia.Cirro
```

```sh
flatpak install --user nexumia de.nexumia.Cirro
```

# What was tested

With flatpak 1.14.6 on Ubuntu, local repositories and a throwaway app and
runtime (2027-01-01): uninstalling keeps the data; B keeps the old
version through `flatpak update`; a bundle installed without uninstalling
is updated back; after republishing an older version `flatpak update`
refuses it and reinstalling from nexumia works. There, `flatpak update
--user --commit=<commit>` also went back, only after republishing.

Not tested: on the phone, against flatpak.nexumia.de, with GNOME
Software, and the clicks on GitHub (nor the Nuntius case by publishing).

[^build-site]: phosh-apps, build-site.sh
