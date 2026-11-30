---
type: Decision Record
title: Download defaults for offline use - original quality, Wi-Fi only, nothing automatic
description: Defaults Nauta and Ephyra share for their offline modes - original files, downloads only on networks that are not metered, smart downloads off, space shown with a remove-all, 500 MB of the disk never used - and that the shared engine gets a request function instead of credentials.
tags: [decision, downloads, offline, shared-code]
generated: { by: claude-code/2.1.332, at: 2026-11-30T12:00:00Z }
---

# Status

Accepted (2026-11-30). Decided by the agent: the offline overviews
(nexumia-de/nauta#53, nexumia-de/ephyra#41) had left these points to
the owner, who delegated open decisions to best practice on
2026-11-30. Posted on both issues.

# Context

Both apps get downloads for offline use and share one engine
([downloads](../downloads.md)). The overviews asked for a default
quality and a default for automatic ("smart") downloads; the sub-issues
left the network default and the space limit open. The apps should
answer the same question the same way.

# Decision

- **Quality: Original.** The file as it is on the server. Converted
  presets are offered in the preferences; one is chosen automatically
  only where the original cannot be had (downloads disabled on the
  server, or not allowed by the user's policy). Originals put no load
  on the server's encoder, are the only form that continues with
  `Range` after a break and can be checked against a known length.
- **Network: Wi-Fi only.** `download_network.DEFAULT` is `WIFI`: a
  network the system does not call metered. Mobile data is a switch,
  off. Streaming is not affected.
- **Nothing automatic.** Smart downloads are off until the user turns
  them on.
- **Storage is visible and reversible.** The preferences show the
  space used and offer Remove All Downloads (Undo toast). No space
  limit by default, but `download_storage.RESERVE`: a download never
  starts when it would leave less than 500 MB free on the disk.
- **The engine takes a request function.** `Downloader` gets
  `open_request(job, headers)` from the app's connection and never an
  address, credentials or a certificate; `tls.py`, the keyring and the
  router are untouched.
- **Nothing runs until allowed.** A new `Downloader` is not allowed to
  download until the app called `set_allowed(True)`, so a forgotten
  network check cannot spend mobile data.

# Consequences

- Large originals (films) fill a phone quickly; the reserve and the
  shown space keep that visible, and the presets are one tap away.
- Each default is one value in an app's settings or one constant here;
  existing downloads keep the quality they were made with.
- App-specific points (Nauta: collections only, no per-song download;
  Ephyra: preset list, smart download numbers) are in the issues'
  decision comments and go into the apps' own decision records with
  their pull requests.
