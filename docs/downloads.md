---
type: Concept
title: Downloads for offline use
description: The download engine of the phosh_toolkit package that Nauta and Ephyra share - a saved queue, resumable files written atomically, room accounting, cancellation, retry and the network condition - and how an app plugs into it without handing over credentials.
tags: [shared-code, downloads, offline, queue, resume, storage, python]
resource: ../lib/phosh_toolkit/downloads.py
generated: { by: claude-code/2.1.332, at: 2026-11-30T12:00:00Z }
sources:
  - id: rfc9110
    resource: https://www.rfc-editor.org/rfc/rfc9110
    title: RFC 9110, HTTP Semantics - Range (14.2), If-Range (13.1.5), 206 and 416, Content-Range (14.4); cited from memory, not re-read on 2026-11-30
  - id: nauta-54
    resource: https://github.com/nexumia-de/nauta/issues/54
    title: Nauta, download albums, playlists and Liked Songs (what the app side needs)
  - id: ephyra-42
    resource: https://github.com/nexumia-de/ephyra/issues/42
    title: Ephyra, keep a movie, an episode or a season on the phone (what the app side needs)
---

# Why

Nauta and Ephyra both get an offline mode (nexumia-de/nauta#53,
nexumia-de/ephyra#41). What to download, the index of what is on the
phone and the pages differ; fetching files in the background does not.
That part is here, once ([code reuse](decisions/code-reuse.md)). The
defaults both apps use: [decision](decisions/download-defaults.md).

Status (2026-11-30): the engine and its tests exist; no app uses it
yet. The apps follow in their own pull requests once a toolkit release
with it is tagged[^nauta-54][^ephyra-42].

# Modules

All without GTK, flat files in `lib/phosh_toolkit/` (the apps'
manifests install `lib/phosh_toolkit/*.py`, so a sub-package would not
be installed, until every app installs with `scripts/install-lib.sh`:
[toolkit usage](toolkit-usage.md#3c-shared-python-package)).

| Module | Job |
|---|---|
| `downloads` | `Downloader`: worker threads over the queue, what the outcome of an attempt does to the queue |
| `transfer_queue` | `Control`, the base of `Downloader` and `Uploader`: allowed/blocked state, add, cancel, pause, resume, telling the listener; the same code for both directions |
| `download_attempt` | `run()`: one attempt at a job, called by a worker: folder check, a file that is there already, room check, then `fetch()`; `classify()`: which failures are retried; the error kinds `TARGET`, `FOLDER`, `FILE`, `ERROR` (apps import them from `downloads`) |
| `download_budget` | `Budget`: the space limit shared by the running jobs |
| `download_fetch` | `fetch()`: one file, `*.part`, `Range`/`If-Range`, length check, atomic rename; `discard()` |
| `download_publish` | `part_path()`, `publish_new()`: a finished part gets its name without replacing a file; `copy_new()`: the same for a copy (Move Downloads); `sync_directory()` |
| `download_queue` | `Queue`, `Job`, `backoff()`: the saved list of files to download; no network, no threads, the clock is passed in |
| `download_storage` | `file_name()`, `safe_name()`, `unique_name()`, `resolve()`, `root_problem()`, `used()`, `free()`, `room()`, `missing()`, `remove_all()`, `remove_parts()`, `RESERVE` |
| `download_network` | `allowed(policy, available, metered, route)`, `metered()` (GLib monitor, then NetworkManager's devices through `network.nm_metered()`), policies `HOME`, `WIFI` (default), `ANY` |

# How an app uses it

```python
from phosh_toolkit import download_network, download_storage
from phosh_toolkit.downloads import Downloader, Job

def open_request(job, headers, cancellable=None):
    # The app's own connection: current route, client certificate,
    # credentials where the server wants them. Runs in a worker thread.
    return connection.open_download(job.id, headers, cancellable)

downloader = Downloader(root, open_request,
                        notify=lambda job: GLib.idle_add(
                            on_change, job, priority=GLib.PRIORITY_DEFAULT),
                        workers=2, limit=settings.space_limit)
downloader.start()
downloader.set_allowed(download_network.allowed(
    settings.download_on, watcher.available, download_network.metered(),
    connection.route))
downloader.add(Job(song_id, "songs/" + download_storage.file_name(
    song_id, suffix), size=size))
```

- **`open_request(job, headers, cancellable=None)`** returns `(status,
  headers, input stream)` exactly as `http.Client.open()` does, with the
  given headers added (`Range`, `If-Range`,
  `Accept-Encoding: identity`). It passes `cancellable` on to
  `Client.open(…, cancellable=cancellable)`; a function without that
  argument is still called with `(job, headers)`, and then a cancel
  ends its request only at the session's 30 s. The engine
  never sees an address, a token, a password or a certificate, and
  logs job ids only. Nauta posts its credentials in the form body,
  Ephyra sets its `Authorization` header; both stay in the app.
- **`notify(job)`** is called from a worker thread (or from the thread
  that called `add()`, `pause()`, …) with a copy of the job that
  changed; state `done` means the file is complete and the job has
  left the queue, which is when the app writes its own index. `None`
  means `allowed` or `blocked` changed. Pass it on with
  `GLib.idle_add(…, priority=GLib.PRIORITY_DEFAULT)`: at the default
  idle priority it never runs while slow frames keep the window
  redrawing (see `tasks` in [shared code](shared-connection.md#modules)).
- **`set_allowed()`**: nothing is requested before the app called it
  with true, and the app calls it again on every network change
  (`network.Watcher` "changed", route resolved). Turning it off stops
  running downloads at the next chunk and keeps their parts.
- **`Job`**: `id` is the app's name for the file, `target` its path
  below `root`. `size` is the exact length when the app knows it (the
  answer is checked against it), `estimate` a guess used only for the
  room check (a converted file). `resumable=False` is for an answer
  that differs between requests (a live conversion): it starts again
  after a break.
- **Many jobs**: `add()` writes the whole queue file every time, so an
  album, a playlist or a library goes in with `downloader.add_many(jobs)`:
  one write, the answers of `add()` as a list, one `notify` per added
  job. A job whose id is queued already stays as it is; one refused
  target (`ValueError`) and none of them is queued. The same way out:
  `downloader.cancel_many(ids)`, one write and the answers of `cancel()`
  as a list. `pause_many(ids)` and `resume_many(ids)` hold and continue
  many jobs, each with one write and one `notify` per changed job. An
  empty list changes nothing: `resume_many([])` leaves `blocked`, while
  `resume()` without an id resumes every job.
- The app keeps the index of finished files (reference counts,
  metadata, quality) and deletes finished files itself;
  `download_storage.remove_all(root)` is "Remove All Downloads",
  `Downloader.used()` the space shown in the preferences.

# One file (`download_fetch`)

- Written to the hidden `.<name>.part` beside the target (mode 600),
  flushed and synced, then renamed over the target and the directory
  synced: a target that exists is complete (in the app's own root; in a
  user's folder see "Never overwrite"). `.<name>.part.json`
  remembers the validator
  (strong `ETag`, else `Last-Modified`) and the length. When a
  download starts again, the old part is removed before the new
  validator is saved, so a crash in between cannot pair old bytes with
  it. The part is opened with `O_NOFOLLOW`: a symbolic link in its
  place is not written through.
- **Resume**: with a part and a validator the request carries
  `Range: bytes=<have>-` and `If-Range: <validator>`, so a file that
  changed on the server comes whole (`200`) instead of as a rest that
  does not fit[^rfc9110]. Without a validator a part is continued only
  when the app gave the exact `size` and the `Content-Range` total
  matches; otherwise the download starts again. A `200` to a range
  request (no range support) starts again with that answer. `416`
  finishes a part that already has the full length and discards any
  other.
- **Checks**: the length the server announces against `size`
  (`DownloadError` kind `size`), the bytes received against that length
  (`incomplete`). A body without a length is checked against `size`
  when the app gave one: a body that ends with the connection can be
  cut short without an error. Without `size` either (live conversion)
  it is complete at its end.
- **Room**: `room(needed)` is asked before the first byte when the
  length is known, and before every chunk (`space`, with the bytes
  missing): another download or another app may take the room meanwhile.
- **Cancel**: a `Gio.Cancellable`, checked between chunks (64 KiB) and
  passed to the request: `Client.open()` ends its wait for the headers
  at once (`HttpError` `cancelled`, which `fetch()` turns into
  `DownloadError` `cancelled`), and so does reading the start of a
  `400`/`403` page, so `stop()`, `pause()`, `cancel()` and
  `set_allowed(False)` also act on a server that is slow to answer.
- The engine checks the answer as `http.Client.request()` does:
  `401` is `HttpError` `auth` with its `WWW-Authenticate` challenge,
  a `400`/`403` certificate page `certificate-required`, a `200`/`206`
  web page (`text/html`, a proxy's login reached through a redirect)
  `proxy-login` and is not saved as the file; any other status but
  `200`/`206` is `server`. `proxy-login` has no `url` here (the engine
  knows no address): the app opens its own. Failures of the request
  come from `http.classify()`; a read error in the body is always
  `network`, also one in the TLS domain (GnuTLS reports a connection
  that ends without `close_notify` as "TLS connection closed
  unexpectedly"), so it is retried and does not block the queue.

# Queue (`download_queue`)

`queue.json` in the downloads directory (a
[state file](shared-connection.md#state-files-state_file): mode 600,
synced, renamed). States: `queued`, `running`, `paused` (by
the user), `failed` (until Retry). A job that was running when the app
closed is queued again on load; progress is not saved, the part file
is the truth. A broken file is kept as `queue.bad`, one that could not be
read as `queue.unread` from the next save on, and the queue starts
empty: the app queues again what its index misses, and a file that is
already complete needs no request. A save that fails (a full disk) is
logged and the queue goes on in memory; it is written with its next
change.

An entry without a usable `id` or `target` (for uploads also `source`) is
skipped. Any other field with a value of the wrong type (`retry_at` that
is no number, a negative size, an unknown state) gets its default, so the
job runs again instead of ending the worker thread that compares it. A
worker looks at the queue at least once an hour (`LONGEST_WAIT`), and when
the end of an attempt cannot be recorded, that job fails with kind
`error` and the worker goes on.

A failure that may pass (network, `5xx`, `408`, `429`, a broken or
mismatching body) waits `backoff()`: 30 s, doubled each time, at most an
hour. A server that asks for a longer pause (`Retry-After` of a `429` or
`503`) gets it, also up to an hour; the user's Retry does not wait for
it. Up to a tenth is added at random (`spread()`), so that devices that
failed together do not return in the same second. After 5 attempts in a
row the job is `failed`. An attempt that took a part it can continue
further than any attempt before starts the count again (the next wait is
30 s), so a large file on a weak connection that breaks many times while
it gets on is not given up; an attempt that got nowhere (the part did
not grow, `resumable` False, a body refused with `size`) counts. The
furthest point is kept per job while the app runs: a server that ignores
`Range` starts the part again on every attempt, and only a restart that
gets further than all earlier ones is progress. Other failures (`404`,
`403`, no room, a file error) are `failed` at once. Being stopped from
outside (network condition, `stop()`) does not count.

# Engine (`downloads`)

- `workers` threads of its own (not the `tasks` pool, which API calls
  need): Nauta two, Ephyra one.
- **Blocked**: `auth`, `certificate-required`, `proxy-login` and `tls`
  stop the whole queue after one request instead of failing every job;
  `Downloader.blocked` holds the error for the app's banner, and
  `resume()` clears it after the user signed in again. An attempt that
  began before a `resume()` cannot block the queue again: with several
  workers one may report the old problem late (nexumia-de/nauta#157).
  Its job is queued again, and the next attempt decides.
- **Room** before each file: `size` (or `estimate`) minus what the
  part holds against `download_storage.room()`: the user's `limit`
  minus the bytes used, and never into the last `RESERVE` (500 MB) of
  the disk. The workers share one count (`download_budget.Budget`):
  `used()` at the start of a job, plus what each running part grew
  since, plus what each other running job still expects (its `size` or
  `estimate` minus its part). The start check and every chunk check
  against it, so two workers together never pass the limit: of two jobs
  that do not fit side by side, the second fails `space` at once
  (nexumia-de/phosh-toolkit#129). An app's `used()` may call
  `Downloader.jobs()`: it runs without the budget's lock, and a job that
  ends during the count, or whose part a restart removes, makes it count
  again (nexumia-de/phosh-toolkit#143). The engine tells the count right
  before a part is published (`Budget.publishing()`): from then on the
  job's bytes are its file's and it expects no more, so the file counts
  once also while its worker still syncs the folder and saves the queue,
  and does not refuse a job that starts then
  (nexumia-de/phosh-toolkit#250). A part that is gone without that is a
  restart, which needs its whole room. What a part
  grows during a count is counted twice, never missed; where only that
  would refuse a job, at its start or at a chunk, it is counted again (up
  to 3 times) while the other jobs wait before their next chunk. Each
  check reads a part's size once, so a chunk written meanwhile is not
  missed (nexumia-de/phosh-toolkit#239). The reserve
  is checked against the disk before every chunk. During a file its part counts as it is on
  disk, not the job's `done` (the last attempt's count, whose part may
  be gone); a part that a restart
  removes (`resumable` False, a `200` to a `Range` request) is removed
  before the room check, so it takes no room.
- A target that is already there (with the right `size`, or any when
  the job has none) is finished without a request; part files an
  older attempt left beside it are removed.
- **Targets** are resolved below `root` and refused if they leave it
  (`..`, absolute, a symbolic link on the way), in `add()` and again
  before the download. `download_storage.file_name(key, suffix)` gives
  a name from the SHA-256 of a server id, as the image cache does.
  Not checked: two jobs must not share a target, and `queue.json`,
  `*.part` and `*.part.json` are the engine's names; targets made with
  `file_name()` in a sub-directory keep both.
- `cancel(id)` removes the job and its part (also a file that became
  complete while it was being cancelled); `cancel_many(ids)`;
  `cancel_all()`; `pause(id)` keeps the part, also when the request that
  was open then fails; `resume(id)` or `resume()` queues paused and
  failed jobs again at once; `pause_many(ids)` and `resume_many(ids)`.
- `stop()` waits 5 s for the workers; one still inside a request ends
  when that returns, also if `start()` was called meanwhile.

# A folder outside the app

For a download folder the user chose (the microSD card, a folder the
file manager shows), see [folders](folders.md). What differs from the
in-app default:

- `queue.json` lives in `state_dir` (the app's data directory), so the
  folder holds media files only; part files are hidden, so other
  players and scanners skip them.
- `external=True`: a missing or read-only `root` blocks the queue with
  kind `folder` instead of being created; `resume()` tries again, the
  queue is kept. A write error while the folder is gone ends the same
  way, not as `failed`; a folder whose `stat()` fails (`EIO`, `ENOTCONN`
  of a pulled card) counts as gone
  ([folders](folders.md#on-fat-and-exfat)).
- **Never overwrite**: with `external=True` a finished part is published
  with `os.link()` (atomic, refuses a taken name) and then unlinked
  (`download_publish.publish_new()`). Where the folder has no hard links
  (FAT/exFAT on a microSD card) `exists()` is checked right before
  `os.replace()`; a file that appears in that window of microseconds is
  still replaced. A file at the target, e.g. one the user copied there
  while the download waited, ends the job `failed` at once with
  `error` `exists` (no retries); the user's file is untouched and the
  complete hidden part stays, so `resume(id)` publishes it without a new
  download once the name is free. The app either asks the user to
  remove the file, or `cancel(id)` (removes the part) and adds the job
  again under a new name (`unique_name()`). The app's own root keeps
  `replace` (hashed names; a complete target is finished without a
  request). `fetch(..., overwrite=False)` is the same for direct use.
- **A file at the target is never taken as finished by size** with
  `external=True`: the job's saved flag `published` (in `queue.json`) is
  set right before the part is published, and a file at the target is
  adopted as done, without a request, only if the flag is set, the part
  is gone and the size fits. So a restart after a genuine publish whose
  job was not yet removed still counts as done. Any other file there
  (a user's file of the same size, or one next to a complete part) ends
  the job `failed` with `exists` at once, no request, the file
  untouched. The flag is cleared (and saved) whenever the part is
  discarded (`cancel`, a size mismatch) and after every failed attempt,
  `exists` or a publish error alike. Apps handle it as above.
- **Move Downloads**: `download_publish.copy_new(source, target,
  cancelled=None, root=None)` copies one finished file to another
  folder through the same hidden part (mode 600) and `publish_new()`.
  The copy is synced before it gets its name, and the directory (with
  any folder made for it) after; a directory sync that fails with
  anything but "not supported" fails the call, so the app may delete
  the old file as soon as the call returns. `cancelled()` is asked
  before every 1 MiB chunk; `InterruptedError` then, which is an
  `OSError`: catch it first. `FileExistsError` means only that the
  name is taken, before anything is copied or, if the file appeared
  meanwhile, after; another name means another copy. A file where a
  folder should be is `NotADirectoryError`. On every failure the part,
  the copy if it already had its name (same inode, so never another
  file) and the folders made for it are removed; the source is never
  touched. A part left by a crash is removed, not written into: it can
  be a second name (hard link) of a finished file. Missing folders get
  the default mode; with `root=` (the user's folder) only folders below
  it are made, and a missing `root`, a card taken out after the app's
  `root_problem()` check, is `FileNotFoundError` instead of a new folder
  on the phone's own storage. Pass it; an app that wants another mode
  makes the folders itself. Which files move, the new names, the room
  check and the index stay in the app.
- `used=` lets the app count its own files, since the folder may hold
  others; `remove_all()` is not for such a folder. It must count a
  finished file as soon as the file has its name, before the app hears
  `DONE`: the engine expects it there, and a file missing in it is room
  for the next job, past the limit.
- `safe_name()` and `unique_name()` build the readable path parts;
  `resolve()` still refuses everything that leaves `root`.

`copy_new()` is tested in `tests/lib/test_download_publish.py`
(2026-12-22); a folder without hard links is a fake `os.link` there, a
failing card a fake `os.fsync`/`os.unlink`, and the power cut only the
order of the `fsync` calls: no real card, no real power cut.

# Not in it

- Which files belong to an album, a playlist or a season, reference
  counts, metadata snapshots, covers and subtitles as such (they are
  jobs like any other), the quality setting, the pages: the apps.
- A periodic sync timer and the Wi-Fi/metered watch: the app wires
  `network.Watcher` to `set_allowed()`.
- Stopping a server-side conversion after a cancelled download
  (Ephyra's `DELETE /Videos/ActiveEncodings`): the app, on the job's
  notification.

# Verified (2026-11-30, cloud container, Ubuntu 24.04, Python 3.12, libsoup 3.4.4)

- 74 tests in `tests/lib/test_download_fetch.py`,
  `test_download_queue.py`, `test_downloads.py`: the real
  `http.Client` against `tests/lib/download_server.py`, which breaks
  connections half way, ignores ranges, changes a file between
  attempts, answers `5xx`/`401`/`404`/`416` and sends bodies without a
  length; login and certificate pages and a TLS error in the body
  through fake answers; queue, room and network condition as pure tests with an
  injected clock.
- By hand: three 1 MiB files through mutual TLS with the credentials
  in a `POST` body, the network condition lost half way, the process
  "restarted" (a new `Downloader` on the same directory); the files
  were continued with `Range` and are identical, no credential in any
  file.
- **Not verified**: a real Navidrome or Jellyfin (their `Range`,
  `ETag`/`Last-Modified` and conversion answers), a real phone
  (metered flag through the network portal, suspend, a full disk), and
  libsoup's behaviour when a body without length breaks. Those belong
  to the apps' pull requests and their on-device checks.
- **Found on the phone (2026-12-02)**: GLib's monitor, and the network
  portal in the Flatpak, reported mobile data as *not metered* on the
  Fairphone 6, so Nauta and Ephyra downloaded over mobile data with
  "Wi-Fi only". NetworkManager there has no primary connection, so its
  global `Metered` stays unknown although the modem device says
  "guessed yes". `metered()` now also asks NetworkManager's active
  devices (`network.nm_metered()`; the apps already have
  `--system-talk-name=org.freedesktop.NetworkManager`): metered when one
  of them is, or is mobile data; a free Wi-Fi the phone is a client of
  next to mobile data counts as not metered. NetworkManager guesses "not
  metered" for every device that is not mobile data, so VPNs
  (WireGuard, Tailscale), bridges and the phone's own hotspot do not
  count as free. A connection the user set to "not metered"
  (`connection.metered no`) does. An active connection that goes away
  while it is read is skipped, so the others still count.
