---
type: Playbook
title: Roll back an app
description: How the owner goes back to the previous version of an app installed from the nexumia Flatpak repository, on the phone and for the repository.
resource: https://github.com/nexumia-de/phosh-apps
tags: [flatpak, rollback, phone, releases]
generated: { by: claude-code, at: 2027-01-01T00:00:00Z }
sources:
  - id: build-site
    resource: https://github.com/nexumia-de/phosh-apps/blob/main/scripts/build-site.sh
    title: phosh-apps, scripts/build-site.sh, read 2027-01-01
---

The nexumia repository keeps no history: every publish builds it anew
(`ostree init`) from each app's newest release,[^build-site] so there is
no older commit for `flatpak update` to go back to. The previous version
is the bundle attached to the app's previous GitHub release.

**These commands are untested**: they were written in a container
without Flatpak.

The examples use Cirro. Replace the app id, the repository name and the
version `1.2.3` (the previous one). The phone is aarch64.

Only stable apps can go back this way. The nightly app (`.Devel`) has
one release that every push replaces.

# On the phone

Look up the installed version, and whether the column *installation*
says `user` or `system`. With `system`, write `--system` for `--user`
below.

```sh
flatpak list --app --columns=application,version,installation,origin
```

Close the app and keep a copy of its data:

```sh
cp -a ~/.var/app/de.nexumia.Cirro ~/de.nexumia.Cirro-backup
```

Download the previous bundle. The release page
(`github.com/nexumia-de/<repository>/releases`) shows the exact tag and
file name; an app of Domus has tags such as `emptio-v1.2.3`.

```sh
curl -fLO https://github.com/nexumia-de/cirro/releases/download/v1.2.3/de.nexumia.Cirro-aarch64.flatpak
```

Remove the new version. This keeps the app's data; do not add
`--delete-data`.

```sh
flatpak uninstall --user de.nexumia.Cirro
```

Install the downloaded bundle:

```sh
flatpak install --user ./de.nexumia.Cirro-aarch64.flatpak
```

An app installed from a bundle gets no updates from nexumia. An older
version may also fail to read data that the newer one has converted; the
copy above is of that newer data.

# Return to updates

Once a fixed version is published:

```sh
flatpak uninstall --user de.nexumia.Cirro
```

```sh
flatpak install --user nexumia de.nexumia.Cirro
```

# Take the bad version out of the repository

So that nobody installs it again, in the browser:

1. The app's repository → *Releases* → the bad release → edit (pencil) →
   tick *Set as a pre-release* → *Update release*.
2. nexumia-de/phosh-apps → *Actions* → *Publish* → *Run workflow*.

The repository then holds the newest release that is not a pre-release.
Whether a phone that already has the bad version takes the older one by
itself is not tested; use the steps above. The fix is a new, higher
version, never the same tag again.

[^build-site]: phosh-apps, build-site.sh
