---
type: Decision Record
title: Uploads go through WebDAV beside the media server
description: Local files reach the user's media folder through a WebDAV folder behind the same proxy and client certificate (rclone serve webdav recommended, nginx dav possible), sent to a hidden part and moved into place without ever replacing a file; not SFTP or SMB.
tags: [decision, uploads, webdav, shared-code]
generated: { by: claude-code/claude-opus-5-5, at: 2026-12-22T18:00:00Z }
---

# Status

Accepted (2026-12-22). Decided by the agent: nexumia-de/phosh-toolkit#115
left the channel and the server side to the owner (`needs decision`)
with WebDAV as its proposal; there was no answer, and the firm's rules
take the issue's recommendation. Noted on the issue.

# Context

Navidrome (Subsonic/OpenSubsonic) and Jellyfin have no upload API, so
Nauta and Ephyra need another way into the server's media folder. The
apps run in a Flatpak on a phone, reach the server through a reverse
proxy with a client certificate, and already have libsoup.

# Decision

- **WebDAV** (`PROPFIND`, `MKCOL`, `PUT`, `MOVE`, `DELETE`) at an address
  the user enters ("Upload Address"), behind the same proxy and client
  certificate as the media server, with its own user name and password
  (HTTP Basic, kept in the keyring).
- **Server side: `rclone serve webdav`** on the media folder is the
  recommendation: one command, works behind any proxy (Pangolin, Caddy,
  nginx). nginx's `dav` module is the alternative where nginx is the
  proxy already. Setup: [uploads](../uploads.md#server-setup-for-the-owner).
- **Never replace a file**: a file of the same length at the target is
  taken as done; any other file fails the upload and stays. The body goes
  to a hidden `.<name>.part` and is moved into place with `Overwrite: F`,
  so the server's scan never sees half a file.
- **One worker, Wi-Fi only by default**, the same network condition and
  retry rules as downloads ([download defaults](download-defaults.md)).
- **The connection test only reads** (`PROPFIND`): it writes nothing
  into the user's library; a read-only folder shows with the first
  upload.

# Alternatives

- **SFTP**: needs an SSH library or `ssh` in the Flatpak, a host key to
  trust, and a port next to the proxy; the client certificate does not
  apply.
- **SMB**: only at home, not through the proxy.
- **A server plugin** (a Jellyfin plugin, a Navidrome change): two
  servers, two code bases, and gone with the next server update; a
  separate channel serves both apps the same way.

# Consequences

- The owner sets up one more service on the server, documented step by
  step.
- No resume: a broken upload starts again from the first byte (WebDAV
  has no standard partial `PUT`). Large films on a weak Wi-Fi take
  longer; nothing is lost.
- Easy to undo: an empty Upload Address turns uploads off; the channel
  is one request function (`upload_channel.Folder`), so another one can
  replace it without touching the queue.
