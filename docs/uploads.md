---
type: Concept
title: Uploads to the media server
description: The upload engine Nauta and Ephyra share - local files go to a WebDAV folder on the user's server (behind the same proxy and client certificate) through a saved queue, never replacing a file, and the server's own scan picks them up; the form part and the server setup.
tags: [shared-code, uploads, webdav, queue, python]
resource: ../lib/phosh_toolkit/uploads.py
generated: { by: claude-code/claude-opus-5-5, at: 2026-12-22T18:00:00Z }
sources:
  - id: rfc4918
    resource: https://www.rfc-editor.org/rfc/rfc4918
    title: RFC 4918, HTTP Extensions for WebDAV - PROPFIND (9.1), MKCOL (9.3, 405 and 409), MOVE and Overwrite (9.9, 10.6, 412), Destination (10.3); cited from memory, not re-read on 2026-12-22
  - id: issue-115
    resource: https://github.com/nexumia-de/phosh-toolkit/issues/115
    title: Upload, local files to the media server through a separate channel (WebDAV)
  - id: rclone-webdav
    resource: https://rclone.org/commands/rclone_serve_webdav/
    title: rclone serve webdav (options --addr, --user, --pass, --htpasswd); not opened from this session
  - id: nginx-dav
    resource: https://nginx.org/en/docs/http/ngx_http_dav_module.html
    title: nginx ngx_http_dav_module (dav_methods, create_full_put_path, dav_access); not opened from this session
---

# Why

Nauta (songs, nexumia-de/nauta#118) and Ephyra (films and episodes,
nexumia-de/ephyra#74) get "upload a file from the phone to my server".
Neither server has an upload API: Subsonic/OpenSubsonic and Navidrome
have none, Jellyfin closed its request without one[^issue-115]. So the
app writes into the server's media folder through a separate channel
the user sets up, and the server's own library scan picks the file up.
Why WebDAV: [decision](decisions/upload-channel.md).

Status (2026-12-22): engine, form part and tests exist; no app uses
them yet. The apps follow in their own pull requests once a toolkit
release with them is tagged.

# Modules

| Module | Job |
|---|---|
| `uploads` | `Uploader`: one worker over the queue, retry with backoff; allowed/blocked, add, cancel, pause and resume come from `transfer_queue.Control`, which `Downloader` uses too ([downloads](downloads.md#modules)) |
| `webdav` | `upload()`: one file (PROPFIND, MKCOL, PUT to a hidden part, length check, MOVE without overwriting); `stat()`, `make_folders()`, `delete()`, `part_path()`, `check_target()` |
| `upload_queue` | `UploadJob`, the entry of the saved queue (`download_queue.Queue` with `job_type=UploadJob`) |
| `upload_channel` | `Folder`: the request function (address, Basic auth, the app's `http.Client`); `Credentials` in the keyring, with the address they are for; `set_address()`; `normalize()` |
| `upload_form` | `UploadForm`: the "Uploads" groups of the connection page (GTK) |

`http.Client.request()` gained `length=`, `progress=` and
`cancellable=`: a `Gio.InputStream` body is streamed from the file,
never held in memory, and never sent again to a redirect.

# How an app uses it

```python
from phosh_toolkit import download_network, download_storage, upload_channel
from phosh_toolkit.uploads import Uploader, UploadJob

login = upload_channel.Credentials.of(keyring, account)
# In a worker: the keyring may prompt.
user, password = login.get()
# login.address, not account.upload_url: that may be another one by now.
folder = upload_channel.Folder(connection.client, login.address,
                               user, password)
uploader = Uploader(data_dir, folder,
                    notify=lambda job: GLib.idle_add(
                        on_change, job, priority=GLib.PRIORITY_DEFAULT))
uploader.start()
uploader.set_allowed(download_network.allowed(
    settings.upload_on, watcher.available, download_network.metered(),
    connection.route))
target = "/".join(download_storage.safe_name(part)
                  for part in (artist, album, f"{n:02d} {title}.flac"))
uploader.add(UploadJob(job_id, str(local_path), target,
                       local_path.stat().st_size))
```

- **Many jobs** go in with `uploader.add_many(jobs)`, one write of the
  queue file for all of them, as for
  [downloads](downloads.md#how-an-app-uses-it); a refused target raises
  `UploadError`. `uploader.cancel_many(ids)` takes many out,
  `pause_many(ids)` and `resume_many(ids)` hold and continue them, also
  with one write each.
- **`Folder`** is the only place with the address and the password; the
  engine calls it as `folder(method, path, headers, body=None,
  length=None, progress=None, cancellable=None)` with paths relative to
  the folder and logs job ids only. It goes through the app's own
  `http.Client`, so the client certificate, the proxy's cookies and its
  Basic login apply as for the server. An app with another
  authentication writes its own function with the same signature; a
  `Destination` header holds such a relative path and must become the
  full address.
- **Network condition**: the same `download_network.allowed()` as
  downloads, default Wi-Fi only ([download defaults](decisions/download-defaults.md)).
  `set_allowed(False)` ends a running PUT at once; it starts again from
  the first byte when allowed again.
- **`notify(job)`** as for downloads: state `done` means the file is on
  the server and the job left the queue; `skipped` True means the same
  file was there already. `None`: `allowed` or `blocked` changed.
- **Target path**: one `download_storage.safe_name()` per part, `/`
  between them. `check_target()` refuses an empty, absolute or `..`
  path in `add()` and before each upload.

# One file (`webdav.upload`)

1. `PROPFIND` (Depth 0) on the target. Nothing there: go on. A file of
   the same length: done, nothing sent (`skipped`). Another file or a
   folder: `UploadError` `exists`, the job fails at once and the file
   on the server is never touched.
2. `PUT` to the hidden `.<name>.part` beside the target, streamed from
   the file with `Content-Length`. A `409` (a folder on the way is
   missing; some servers answer `404`) creates the folders top-down with
   `MKCOL` (`405`: there already) and sends again. A missing upload
   folder itself is never created: its `MKCOL` fails with `409`.
3. `PROPFIND` on the part: its length must be what was sent, else it is
   deleted and the attempt fails `size` (retried). libsoup sends a
   `PUT` once more by itself when a reused connection drops, with what
   is left of the stream; this check is what catches that.
4. `MOVE` to the target with `Overwrite: F`: atomic on the server, and
   `412` if a file appeared meanwhile (`exists`, the part is deleted).
5. `PROPFIND` on the target once more: a server that kept the body of
   an earlier broken attempt could have written it over the part. A
   wrong length removes the file (it is ours: moved there without
   overwriting) and fails `size`.

Nothing resumes: WebDAV has no standard partial `PUT`. A broken upload
starts again from the first byte; the part on the server is overwritten
by the next attempt and deleted on cancel or pause (when the network
allows; a part left behind is hidden and has no media suffix, so no
scan takes it). A body that is not WebDAV (a `text/html` page, a proxy's
login reached through a redirect) is `proxy-login`, as for downloads.

# Queue and engine

`uploads.json` in the app's data directory: the download queue's file
format and rules (`download_queue.Queue`: states, a running job queued
again after a restart, a broken file kept as `.bad`, one that could not
be read as `.unread`). One worker: a phone's upload is the slow
direction, and one file at a time keeps the server's scan from seeing
many half-done folders.

- **Retried** with `backoff()` (30 s doubled, at most an hour; longer if
  the server's `Retry-After` asks for it,
  [as for downloads](downloads.md#queue-download_queue); 5 attempts then
  `failed` until Retry): `network`, `5xx` (`507`, the server's disk is
  full, too), `408`, `429`, `size`.
- **Failed at once**: `exists`, `source` (the local file is gone or not
  readable), `target`, any other `4xx` (`403`: a read-only folder).
- **Blocked** (the whole queue, `Uploader.blocked`, `resume()` after the
  user acted): `auth`, `certificate-required`, `proxy-login`, `tls`.
- Not counted as a failure: stopped by the network condition or `stop()`.

# Form part (`upload_form`)

`UploadForm(account, keyring, client, description=…)` gives two groups
for the app's connection page: "Uploads" with **Upload Address**,
**Upload User Name** and **Upload Password**, and a button row
(`widgets.button_row()`: `AdwButtonRow`, an activatable `AdwActionRow`
on libadwaita 1.5) **Test Upload Folder**. The test is a `PROPFIND` on
the folder through the app's client (an edit of a field drops a running
test): "The upload folder is ready", or the reason under the
group with the row marked (wrong login, no folder, a file instead of a
folder, certificate, proxy). `apply(account)` saves `upload_url`
(`""` turns uploads off and removes the login) and the login as one
keyring secret of kind `upload_channel.KIND` (`upload-login`; add it to
the app's keyring labels). The test does not write: a read-only folder
shows up with the first upload (`403`, failed at once).

The login is read and written in a worker, because the keyring's unlock
prompt would freeze the window
([why](shared-connection.md#the-keyring-and-the-main-thread), #286):

- The form shows at once and fills in the login when the keyring has
  answered; what was typed meanwhile stays. A new password alone gets the
  saved user name, another user name does not get the saved password.
  `form.reading.then(callback)` waits for it, and `check()` does so by
  itself.
- `form.unsaved` says whether the fields differ from what is kept. An app
  that asks about unsaved changes uses it instead of comparing the fields
  with their values right after making the form: those have no login yet,
  so the late one would count as a change.
- `apply(account, done)` writes in a worker and calls `done(error)` on the
  main loop; several are written in their order. Save the account and
  read the login (`Credentials.get()`, itself a keyring call) from there
  on. `apply(account)` without `done` **still blocks**.
- A login that could not be read (prompt dismissed) is not forgotten by
  saving with empty login fields; typing one replaces it, and turning
  uploads off removes it. The same holds for a login of another address.

# The login and its address

The address is in the account file, the login in the keyring, and either
can refuse a save: after a dismissed unlock prompt the keyring still has
the login from before. It must not go to the new address (#321,
nexumia-de/ephyra#189, nexumia-de/nauta#254). So the keyring entry names
its address:

```json
{"user": "anna", "password": "…", "address": "https://media.example.org/dav"}
```

- `Credentials.of(keyring, account)` gives only the login stored for
  `account.upload_url`. For another one `read()` raises `OtherAddress`, a
  `KeyringUnavailable`: unknown, not none, so nothing removes a login that
  may just be being saved. `get()` gives `("", "")`.
- An entry **without an address** (Ephyra up to 0.8.0, Nauta up to 0.7.2)
  is read only while the account says that its address has not changed
  since: it has `upload_login_addressed` (Ephyra) or `upload_login_named`
  (Nauta), and that is false. Both names are in users' account files and
  stay. An account with neither field reads no such entry; a new app needs
  no field.
- `set_address(account, url)` sets the address and notes the first change
  in that field. `UploadForm.apply()` uses it on the account it is given;
  an app that gives it a copy takes over both fields once the login is
  kept, not before: until then the old address keeps its old login.
- `Credentials(keyring)` without an address checks nothing. It is for
  removing the login (`set("", "")`), never for sending it.

Tests `tests/lib/test_upload_address.py`, with a stand-in keyring. Checked
once by hand with a real gnome-keyring (2027-01-01): entries stored by
toolkit v0.33.2 and by both apps' wrappers are read, and after a save
refused by the locked keyring the old login is not given for the new
address at the next start. Not tested through the Secret portal.

# Server setup (for the owner)

The folder must be reachable at an address behind the same reverse
proxy and client certificate as the media server, e.g.
`https://media.example.org/dav/music/`, and be the folder (or a folder
inside the one) the media server scans. Two ways:

**rclone** (a separate process, its own login)[^rclone-webdav]:

```sh
rclone serve webdav /srv/music --addr 127.0.0.1:8081 --baseurl /dav/music --htpasswd /etc/rclone/upload.htpasswd
```

and in the proxy, `location /dav/music/ { proxy_pass http://127.0.0.1:8081; }`
next to the media server's location.

**nginx** itself (no extra process)[^nginx-dav], when `/srv/dav/music`
is the music folder (or a bind mount of it):

```nginx
location /dav/music/ {
    root /srv;
    dav_methods PUT DELETE MKCOL MOVE;
    dav_ext_methods PROPFIND OPTIONS;
    create_full_put_path on;
    dav_access user:rw group:rw;
    client_max_body_size 0;
    auth_basic "Uploads";
    auth_basic_user_file /etc/nginx/upload.htpasswd;
}
```

`PROPFIND` needs the `dav_ext` module (`libnginx-mod-http-dav-ext` on
Debian). `client_max_body_size 0` lets films through. Whatever a server
does with a broken body, the length checks above keep a short file out
of the library. The
files belong to the user nginx or rclone runs as: the media server must
be able to read them. The scan: Navidrome's watcher or its scheduled
scan, Jellyfin's real-time monitoring or scheduled library scan.

# Not in it

- Which files to offer for upload, the list page and progress display,
  the app's setting for the network: the apps (nexumia-de/nauta#118,
  nexumia-de/ephyra#74).
- Telling the server to scan at once: both servers have an API for it
  (Subsonic `startScan`, Jellyfin `POST /Library/Refresh`); the app may
  call it with its own login on a `done` notification.

# Verified (2026-12-22, cloud container, Python 3.13, libsoup 3.6)

- 23 tests in `tests/lib/test_uploads.py`: the real `http.Client`
  against `tests/lib/webdav_server.py`, which breaks a `PUT` half way,
  keeps fewer bytes, answers `503`/`401`/`403`, reads slowly; a file
  that appears during the upload and a part written over before the
  move through a wrapped request function. 4 tests in
  `test_upload_form.py` with real widgets. Screenshots of the form at
  360×720 and 1000×700.
- **Not verified**: rclone and nginx as the server, a real proxy with
  client certificate, and on the phone a large file over Wi-Fi with the
  Wi-Fi lost half way (`on device`, [owner checks](owner-checks.md#uploads-to-the-server-issue-115)).
