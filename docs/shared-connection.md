---
type: Concept
title: Shared connection and playback
description: The phosh_toolkit Python package that server clients (Ephyra, Nauta) share - HTTP with client certificates, local/remote route with server id check, keyring, connection form, media proxy, playbin player and image cache - and how an app plugs into it.
tags: [shared-code, location, connection, mtls, tls, networkmanager, keyring, proxy, gstreamer, python]
resource: ../lib/phosh_toolkit/
generated: { by: claude-code/2.1.317, at: 2026-11-04T12:00:00Z }
sources:
  - id: soup-cert
    resource: https://gnome.pages.gitlab.gnome.org/libsoup/libsoup-3.0/method.Message.set_tls_client_certificate.html
    title: libsoup 3, soup_message_set_tls_client_certificate
  - id: pangolin-header
    resource: https://github.com/fosrl/pangolin/blob/9af8dad/server/routers/badger/verifySession.ts
    title: Pangolin, verifySession (header auth, headerAuthChallenged), commit 9af8dad (2026-11-02)
  - id: badger
    resource: https://github.com/fosrl/badger/blob/2b781d2/main.go
    title: Pangolin's Traefik plugin Badger, main.go, commit 2b781d2 (2026-10-21)
  - id: jellyfin-auth
    resource: https://github.com/jellyfin/jellyfin/blob/804eb74/Jellyfin.Server.Implementations/Security/AuthorizationContext.cs
    title: Jellyfin, AuthorizationContext (GetAuthorizationDictionary), commit 804eb74 (2026-11-03)
  - id: nm-dbus
    resource: https://networkmanager.dev/docs/api/latest/spec.html
    title: NetworkManager D-Bus API (ActiveConnections, AccessPoint.Ssid)
  - id: glib-networking-p12
    resource: https://gitlab.gnome.org/GNOME/glib-networking/-/blob/2.90.1/tls/gnutls/gtlscertificate-gnutls.c
    title: glib-networking 2.90.1, gtlscertificate-gnutls.c (maybe_import_pkcs12)
  - id: glib-networking-session
    resource: https://github.com/GNOME/glib-networking/blob/2.80.0/tls/base/gtlsconnection-base.c
    title: glib-networking 2.80.0, gtlsconnection-base.c (g_tls_connection_base_constructed); 2.90.1 read as well
---

# Why

The owner runs self-hosted servers that are reachable

- **at home** directly on the LAN, e.g. `http://192.168.1.10:8096`;
- **elsewhere** through a public URL behind a reverse proxy that
  requires a **client certificate** (mutual TLS).

Ephyra (Jellyfin) built the client side for this first; Nauta
(Navidrome) needs the same, so the code moved here
([code reuse](decisions/code-reuse.md)). Pulling it into an app:
[toolkit usage](toolkit-usage.md#3c-shared-python-package).

# Used by

| App | Modules |
|---|---|
| [Ephyra](https://github.com/nexumia-de/ephyra) (Jellyfin) | all except `testing` in the app (tests use it); `network` through `router`; `proxy_basic` off; `release_notes` from nexumia-de/ephyra#7 on; `downloads` with `download_*` not yet, from nexumia-de/ephyra#42 on; `uploads` with `upload_*` and `webdav` not yet, from nexumia-de/ephyra#74 on; `download_publish.copy_new()` instead of its own copy step in `offline/relocate.py` once it adopts the toolkit tag with it (nexumia-de/phosh-toolkit#132); `closing` from nexumia-de/ephyra#169 on |
| [Nauta](https://github.com/nexumia-de/nauta) (Navidrome, MeTube) | all except `testing` in the app (tests use it); `network` through `router`; `proxy_basic` on; `downloads` with `download_*` not yet, from nexumia-de/nauta#54 on; `uploads` with `upload_*` and `webdav` not yet, from nexumia-de/nauta#118 on; `download_publish.copy_new()` instead of its own copy step in `offline_move.py` once it adopts the toolkit tag with it (nexumia-de/phosh-toolkit#132); `closing` (with `weakly` from `widgets`) from nexumia-de/nauta#207 on |
| [Pulsus](https://github.com/nexumia-de/pulsus) (Amazfish's data, display only) | `settings`, `style`; `feedback` with the modules it imports (`http`, `redirects`, `keyring`, `tasks`) from nexumia-de/pulsus#15 on; `whats_new` (with `whats_new_dialog`) and `release_notes` from nexumia-de/pulsus#76 on; `closing` (with `weakly` from `widgets`) from nexumia-de/pulsus#78 on |
| [Cirro](https://github.com/nexumia-de/cirro) (rain radar) | `style`; `feedback` with the modules it imports (`http`, `redirects`, `keyring`, `tasks`) from nexumia-de/cirro#84 on; `location` and `flatpak/libshumate.yml` from nexumia-de/cirro#49 on; `services`, `geocode` and `place_search` (with `widgets`) from nexumia-de/cirro#143 on; `whats_new` (with `whats_new_dialog`) and `release_notes` from nexumia-de/cirro#169 on; `closing` (with `weakly` from `widgets`) from nexumia-de/cirro#172 on |
| [Mirage](https://github.com/nexumia-de/mirage) (Location Simulator) | `settings`, `style`, `location` and `flatpak/libshumate.yml`; `feedback` with the modules it imports (`http`, `redirects`, `keyring`, `tasks`); `services`, `geocode` and `place_search` (with `widgets`) from nexumia-de/mirage#20 on; `whats_new` (with `whats_new_dialog`) and `release_notes` from nexumia-de/mirage#75 on; `closing` from nexumia-de/mirage#77 on; `headline` from nexumia-de/mirage#85 on |
| [Taberna](https://github.com/nexumia-de/taberna) (Good Places) | `settings` (its settings file); `feedback` with the modules it imports (`http`, `redirects`, `keyring`, `tasks`), `release_notes`, from nexumia-de/taberna#50 on; `style` with the style row (nexumia-de/taberna#9), `location` and `flatpak/libshumate.yml` with the map (milestone M1); `whats_new` (with `whats_new_dialog`) from nexumia-de/taberna#123 on; `closing` and `widgets` (`weakly`) from nexumia-de/taberna#125 on |
| [Vestigia](https://github.com/nexumia-de/vestigia) (Dawarich) | `location` and `flatpak/libshumate.yml`, from nexumia-de/vestigia#6 on; `http` (with `redirects`), `keyring`, `settings`, `style`, `tasks`, `widgets`, `feedback` with the modules it imports; `testing` in tests; `tls` and `certificate` (client certificate, no route or connection form) from nexumia-de/vestigia#53 on; `whats_new` (with `whats_new_dialog`) and `release_notes` from nexumia-de/vestigia#93 on; `certificate_rows` instead of its own copy once it adopts the toolkit tag with it (nexumia-de/phosh-toolkit#88); `closing` (with `weakly` from `widgets`) from nexumia-de/vestigia#96 on |
| [Reperio](https://github.com/nexumia-de/reperio) (Find My Device) | `http` (with `redirects`) in `fmd/api.py`, from nexumia-de/reperio#14 on; `keyring` in `fmd/keys.py` (the account's two keys), from nexumia-de/reperio#27 on; `settings`, `style` (preferences), `tasks`, `widgets`, `location` (the `locate` command), `feedback` and `release_notes` from nexumia-de/reperio#15 on; `whats_new` (with `whats_new_dialog`) from nexumia-de/reperio#110 on; `closing` (with `weakly` from `widgets`) from nexumia-de/reperio#112 on; `headline` from nexumia-de/reperio#118 on |
| [Pensum](https://github.com/nexumia-de/pensum) (Super Productivity's data) | `settings`, `style`; `feedback` with the modules it imports (`http`, `redirects`, `keyring`, `tasks`); `whats_new` (with `whats_new_dialog`) and `release_notes` from nexumia-de/pensum#174 on; `closing` and `widgets` (`weakly`) from nexumia-de/pensum#176 on |
| [Semita](https://github.com/nexumia-de/semita) (Venue Map) | `settings`, `style`, `tasks`; `http` (with `redirects`) in `semita/api/`; `route` for `normalize()` and `AddressError` only, no `router`; `widgets`; `headline`; `closing` (with `weakly` from `widgets`); `feedback` with the modules it imports (`keyring`); `whats_new` (with `whats_new_dialog`) and `release_notes`; `testing` in tests; all from its first version on |
| [FP6 Settings](https://github.com/nexumia-de/fp6-settings) (Fairphone 6) | `settings`, `style`, `tasks`, `redact`; `feedback` with the modules it imports (`http`, `redirects`, `keyring`); `release_notes`; `testing` in tests; `closing` from nexumia-de/fp6-settings#26 on |

`whats_new` (#196, in the toolkit from `v0.21.0` on) is used by every app
above except FP6 Settings, which has no releases, so no notes to show.

`closing` (#200, in the toolkit from `v0.22.0` on) is used by every app
above ([closed pages](closed-pages.md#measured)).

A change to a module is adopted in every app listed for it, in the same
task (`AGENTS.md`, "Shared code"). Keep this table current.

The first column is also the list of apps `scripts/check-consumers.sh`
tests a toolkit change against ([consumer check](consumer-check.md)): a
row needs the app's GitHub link there, and the table ends at the heading
"Modules". Run that script before the pull request of a change to a
module.

# Modules

| Module | GTK | What |
|---|---|---|
| `http` | no | `Client(user_agent)`: libsoup 3, one session per worker thread, which the main loop never touches ([below](#sessions-and-the-main-loop-http)), optional `certificate` and `tls_database`, `open()` streams an answer (also for a `POST` body) and takes a `cancellable` that ends the wait for the headers; errors as `HttpError` with `kind` `network`, `tls`, `certificate-required`, `auth` (401), `server`, `cancelled`, and the `headers` and `body` of the answer ([below](#answers-and-errors-http_headers-http)) |
| `http_headers` | no | `Headers`: the headers of an answer, a dict that also keeps repeated ones (`get_all`, `get_one`); `retry_after(headers, now)`: the seconds a server asks to wait |
| `redirects` | no | Redirect rules of `http.Client` (`next_hop`, `is_downgrade`, `carried_headers`) and `origin(url)`, the key of the per-origin headers |
| `tls` | no | `load(data, password)` for PKCS #12 or PEM with key, `describe(cert)` |
| `route` | no | `normalize(text)` (no scheme → `https://`; user info is refused), `candidates(remote, local, home_networks, ssids)`, probe `TIMEOUT` |
| `network` | no | `current_ssids()` and `nm_metered()` from NetworkManager, `Watcher` ("changed", debounced 1.5 s, from GLib's network monitor and NetworkManager's signals; `close()` ends both and drops a pending "changed") |
| `router` | no | `Router`: base class of an app's connection (state, `base_url`, `resolve()`, `call()`); `probe_addresses()` for setup |
| `settings` | no | `app_dir(kind, app)` for the XDG directories, `JsonStore(path, cls, version)` for the account file (mode 600); a file that is not JSON, or whose top level or `account` is not an object, is moved to `<name>.bad` and a fresh object returned; one that could not be read stays ([state files](#state-files-state_file)) |
| `state_file` | no | `StateFile(path)`: the JSON file below `JsonStore` and the transfer queues ([below](#state-files-state_file)) |
| `keyring` | no | `Keyring(schema, labels, memory_env)`: libsecret, memory fallback (a copy kept after a failed store goes with the next store the keyring takes); `session_only(kind)` is true while a secret is only in memory, so the app can say it is gone after a restart, when `lookup` gives what the keyring had before, an older value or `None` (false in the `memory_env` test mode); `read(kind)` is `lookup` that raises `KeyringUnavailable` when the keyring could not be asked (no libsecret or Secret portal, unlock prompt dismissed) instead of answering `None` as for "no entry"; outside a Flatpak that includes a keyring never unlocked since login, which `read` and `lookup` ask to unlock when it has the app's entry; each failed `read` or `lookup` of a locked keyring prompts again, so never repeat it on a timer; `clear(kind)` is `True` when the entry is gone or never was there and `False` when it may still be there (keyring locked or not reachable, no libsecret): after a sign-out the app then says so or tries again later. Outside a Flatpak `clear` never prompts, in a Flatpak the Secret portal may, so call it in a worker thread there. `read_object(kind)` and `update_object(kind, changes)` are for a secret that is a JSON object with several entries: changing one never drops others that could not be read ([below](#what-the-keyring-did-not-tell)) |
| `certificate` | no | `CertificateFile(path, keyring)`: private copy (mode 600), password in the keyring |
| `proxy`, `proxy_tee` | no | `MediaProxy(forward, tee=None)`: local HTTP proxy for GStreamer; the optional `tee(path, status, headers)` hook hands a completely streamed answer to the app, for a play cache (below) |
| `media`, `playbin`, `tracks` | no | `Media(uri, video=True, audio_position=None, proxy=None)`: `playbin3` with a `GtkMediaStream`-like API, audio track choice, no subtitles |
| `folders`, `folder_picker`, `folder_group`, `folder_row` | picker, group and row | A list of media folders and a single folder the user chooses through the file chooser portal; `FolderGroup`, `FolderRow` ([folders](folders.md)) |
| `downloads`, `transfer_queue`, `download_attempt`, `download_fetch`, `download_publish`, `download_queue`, `download_storage`, `download_network`, `download_budget` | no | `Downloader(root, open_request, notify)`: files for offline use, queued, resumable, written atomically, within a space limit shared by its workers and a network condition; a root outside the app with `state_dir`, hidden parts, `safe_name()` ([downloads](downloads.md)) |
| `uploads`, `webdav`, `upload_queue`, `upload_channel`, `upload_form` | form only | `Uploader(state_dir, send, notify)`: local files to a WebDAV folder beside the server, queued, one at a time, never replacing a file, with the download network condition; `UploadForm` for the connection page ([uploads](uploads.md)) |
| `redact` | no | `redact(text, secret)`: text for a log line without the media proxy's secret and queries |
| `tasks` | no | `run(fn, done)`: worker thread, result on the main loop at `GLib.PRIORITY_DEFAULT` (an idle source waits behind every redraw and never runs while slow frames keep a spinner or video redrawing; apps hand their own worker results over the same way); `fn`, `done`, the arguments and the result or error are let go on the main loop, never on the worker, so a call may hold the last reference to a closed page (#165). `Answer(fn, done, *args, after=)` is a call whose end others can wait for: `then(callback)`, `arrived`; with `after` it starts once another one has arrived |
| `collector` | no | `install()`: Python's cycle collector runs on the main loop only, looked at every 5 s (all objects at the latest after 5 minutes, unless the app is idle), never on a worker, where it freed closed pages while the main thread drew and crashed GTK (nexumia-de/nauta#153). `tasks` installs it on import, `closing.Closer` when it is made; an app with other threads and neither of them calls it itself. It starts with the main loop; a process without one keeps Python's automatic runs. `free(object)` collects a closed window at once and again while a worker holds it; `closing` calls it (#253) |
| `images` | GDK | `ImageCache(directory, call)`: disk and memory cache of textures; files are named after the SHA-256 of the key, so a key built from server data never chooses the path; on start a worker deletes every entry of `directory` whose name is not 64 lower-case hex characters (files of older versions named after the key, subdirectories; symbolic links are removed, not followed), except a temporary file changed in the last 10 minutes, which a fetch may be writing; files are written to a temporary name and renamed, and a cached file that does not decode is deleted and fetched once more, so a write cut short never hides an image for good |
| `style` | yes | `apply(style)`, `style_row(current, changed)`: Follow System / Light / Dark ([accent decision](decisions/app-accent-colours.md)) |
| `i18n`, `i18n_de` | no | `use(locale)`: the toolkit's own texts in the app's language, English by default ([translations](translations.md)) |
| `weak` | no | `weakly(method)`, the handler for a widget inside the object whose method it calls ([closed pages](#closed-pages-weakly)); apps import it as `widgets.weakly` |
| `widgets` | yes | `spinner()`, `loading_page()`, `error_page()`, `Ratio`; passes on `weakly`; `unparent_children_on_destroy(widget)` for a custom widget that calls `set_parent()` (PyGObject never calls a `do_dispose` override) |
| `closing` | yes | `Closer(package)`: `follow(window, nav)` empties the app's closed pages and dialogs so that they are freed, `replace(nav, pages)`, `free_window(window)` for an app that runs on without a window, collected on the main thread; `closed(page)` for late answers, `keep(page)` for a page shown again ([closed pages](closed-pages.md)) |
| `proxy_login` | yes (WebKitGTK 6) | `make_page()`/`sign_in()`: the proxy's own login in a web view, `CookieJar` for its session cookies, `ProxyCredentials` for its HTTP Basic auth |
| `certificate_rows` | yes | `CertificateRows(window, certificates, has_certificate, on_edit=, on_refresh=, on_error=)`: the Client Certificate row (choose, remove) and the certificate password row, `choose_data()`, `certificate()`, `apply(account, done)`; `add_to(group)`. The saved certificate is read in a worker ([below](#the-keyring-and-the-main-thread)). For apps that need the certificate but not the connection form; `ConnectionForm` uses it too |
| `connection_form` | yes | `ConnectionForm`: server address, client certificate (through `certificate_rows`), home Wi-Fi groups |
| `home_networks`, `connection_check` | yes | parts of `ConnectionForm`: `HomeNetworks` is the home Wi-Fi list (saved networks, Add Current Wi-Fi, Add Wi-Fi by Name); `connection_check` is `check()` with the proxy's login page and `describe_error()`. Apps keep importing `ConnectionForm` and `describe_error` from `connection_form` |
| `form_message` | yes | `FormMessage(group)`: the wrapping error or note line under a preferences group ([form messages](#form-messages)) |
| `headline` | yes | `Headline(icon_size=64)`: the headline of a page that shows a state, icon, `title-1` heading and one dimmed line ([state headline](#state-headline-headline)) |
| `location` | yes (libportal) | `Location(distance_m)`: own location through the XDG location portal, signals `changed(latitude, longitude, accuracy)` and `failed(message)` ([own location](#own-location-location)) |
| `release_notes` | `add_to()` only | `add_to(dialog, app_id, source=None)`: "What's New" of an `AdwAboutDialog` from the app's metainfo; without GTK `find()`, `newest()`, and for `whats_new` `releases()`, `new_since()`, `worth_a_toast()` ([What's New](#whats-new-release_notes)) |
| `whats_new`, `whats_new_dialog` | yes | `install(app, source=None)`: action `app.whats-new` with the notes of the missed releases; `announce(add_toast)` shows the toast after an update ([after an update](#after-an-update-whats_new)) |
| `feedback`, `feedback_dialog`, `feedback_report`, `feedback_github` | dialog only | `install(app, repo=…, app_name=…, version=…)`: action `app.report-problem` with the Report a Problem dialog; `issue_url(repo, version)` for the About dialog; `feedback_dialog` is the dialog, `feedback_report` and `feedback_github` (no GTK) build the issue and send it ([feedback](feedback.md)) |
| `services`, `geocode`, `place_search` | dialog only | Place search and place names from Nominatim within its usage policy, a search dialog, and a switch file that moves or pauses a public service without a release ([place search](place-search.md)) |
| `testing` | no | `make_pki()` (its `client.p12` is one GLib reads, see [mutual TLS](#mutual-tls-tls-http-certificate)), `server_context()`, `run_until()` for the apps' tests; `run_until()` prints the stacks of all threads before its `TimeoutError`, so a hang that only happens in CI can be read from the run's log |

Nothing in the package names an app, a server product or a URL, except
where a module is for one service: GitHub in `feedback_github`, Nominatim
and OpenStreetMap in `geocode` and `place_search`.

## Names apps import

A module's interface is what its row above and its section name. A few
names live in one module and are imported by apps from another, which
only passes them on: `http.origin`, `proxy.redact`,
`connection_form.describe_error`, `widgets.weakly`, the error kinds
`downloads.ERROR`/`FILE`/`FOLDER`/`TARGET` and
`uploads.CANCELLED`/`EXISTS`/`SIZE`/`SOURCE`/`TARGET`/`UploadError`.
Nothing in the passing module uses them, so a clean-up of unused imports
would remove them and break the apps at their next toolkit tag.
`tests/lib/test_public_names.py` lists them and fails when one goes or
when a new `noqa: F401` import is not listed; where a module has
`__all__`, the names are in it.

# Closed pages (`weakly`)

A button whose `clicked` handler is a method of the page around it (or a
lambda with `self`) keeps that page for good (#199): the button's parent
holds the button too, and Python's cycle collector follows a widget's
handlers only while nobody but Python holds the widget, so it never sees
the cycle. Every toolkit widget and form therefore connects its own
children with `widgets.weakly(self._on_…)`, which calls the method while
its object lives. For a widget that is GTK's object, not Python's: with
PyGObject 3.56 a shown widget loses its Python object once no Python code
refers to it (3.48 kept it if it had attributes). In v0.22.0 `weakly()`
watched the Python object, so with the GNOME 51 runtime's PyGObject
(3.58.1) the buttons of the report dialog do nothing: do not pin v0.22.0.

- A widget (`FolderGroup`, `FolderRow`, `ReportDialog`, `SearchDialog`)
  lives while it is shown. `ConnectionForm`, `UploadForm`,
  `CertificateRows` and `HomeNetworks` are no widgets: whoever makes one
  keeps it (`self.form = …`), otherwise its buttons do nothing.
- A running `check()` holds its form, so the fields are there for the
  answer although the page was closed.
- What the app connects itself (a handler on `form.remote`, on
  `FolderGroup`'s "changed") is the app's to connect weakly.
- `run_dispose()` on the parts of a closed page is no way out: it crashed
  or hung GTK 4.14 (nexumia-de/nauta#180).
- An app's own pages and dialogs are emptied by `closing.Closer`:
  [closed pages](closed-pages.md).

`tests/lib/test_closed_widgets.py` shows each of them in a window, takes
it out and checks that it is gone (GTK 4.14.5, libadwaita 1.5.0); a new
widget with handlers on its own children gets a test there.

# State files (`state_file`)

`settings.JsonStore` and the transfer queues (`download_queue.Queue`)
keep their JSON in a `StateFile`. Until #280 a read error was taken for a
broken file: the good account file was renamed and the user signed out.

- **Broken** (not JSON, or JSON of another shape): renamed to
  `<name>.bad`, for a bug report; the caller starts over. When the rename
  fails too, the app starts all the same.
- **Not readable** (any `OSError` but a missing file: a bad block, no
  permission): the file stays. `JsonStore.load()` returns a fresh object,
  not an error, because the apps load the account while they start and
  have no place to show one. The next start reads the file again. Apps
  save that object sooner or later, so the first `save()` after such a
  `load()` renames the unread file to `<name>.unread`, where it can be
  recovered by hand; there is one, the latest. This holds for the whole
  process and every store with that path, also when a `load()` in between
  worked: another part of the app may still hold the fresh object (Day
  Planner's window and its reminder watch load the same store).
- **Saved** to `<name>.tmp`, synced, then renamed: after a power cut there
  is the old file or the new one. The directory is not synced, so it may
  be the old one. Not tested: a real power cut.

# Route (`route`, `router`)

The account stores a remote address, an optional local address and a
list of home Wi-Fi names (SSIDs). `route.candidates()` orders them:

| Situation | Tried in order |
|---|---|
| Connected to a listed home Wi-Fi | local, then remote |
| Other Wi-Fi or mobile data | remote only |
| No home list, or NetworkManager not reachable | local, then remote |
| Only one address set | that one |

`Router` asks each candidate who it is with the app's `probe(url,
timeout)` (no credentials; 3 s for the local address, 15 s for the
remote one). The first one that answers **with the server id stored at
sign-in** is used; another server at the same LAN address never gets
the credentials. The route is chosen again when the network changes,
and once after a call that failed with a network error (`Router.call`
retries through the new route). A `401` calls the app's
`unauthorized()`.

**Switching while the app runs** (the owner: "app running, Wi-Fi gone,
it stays on the local address", 2026-11-04). Three gaps, closed:

- `network.Watcher` listened only to `Gio.NetworkMonitor`. In the
  Flatpak that is the network portal, which reports what the host's
  monitor reports and may say nothing while the network stays
  "available" (Wi-Fi to mobile data). The watcher now also subscribes
  to NetworkManager's `PropertiesChanged` on its root object
  (`ActiveConnections`, `PrimaryConnection`, `State`, `Connectivity`),
  which the app may already talk to (`--system-talk-name`).
- Leaving a Wi-Fi comes as several changes; the first search can still
  see the home Wi-Fi (and reach the local address). A `resolve()` while
  a search runs used to be dropped; now the router searches once more
  when the first search ends, and the waiting callbacks get that
  answer.
- A song already streaming kept its connection to the old address until
  a 30 s timeout. `MediaProxy.follow(router)` cuts the running upstream
  reads when the router moves to another address (`reroute()`);
  GStreamer's HTTP source then reconnects with a `Range` from where it
  was and gets the new address from `forward()`. Tested with real
  GStreamer (`tests/lib/test_media.py`).

**Strict mode** (`Router.strict_local = True`, `route.candidates(…,
strict=True)`) is for servers that can't say who they are before the
credentials are sent (Subsonic has no public server id): the local
address is then tried only on a listed home Wi-Fi that NetworkManager
reports, never "everywhere" as a fallback.

An app subclasses `Router` and implements `probe`, `addresses` and
`server_id`; `resolved(kind, url, info)` lets it take the server name
from the probe answer.

**SSID**: read from NetworkManager on the system bus
(`ActiveConnections` → `Type == 802-11-wireless` → `SpecificObject` →
`AccessPoint.Ssid`, falling back to the connection's `Id`)[^nm-dbus].
The Flatpak needs `--system-talk-name=org.freedesktop.NetworkManager`.
Without access the app tries the local address first everywhere, which
the server id check keeps safe.

# Mutual TLS (`tls`, `http`, `certificate`)

- The user picks a **PKCS #12** file (`.p12`/`.pfx`, with password) or a
  **PEM** file with certificate and unencrypted key. The app keeps a
  private copy (mode 600) in its data directory and the PKCS #12
  password in the keyring.
- Loaded with `Gio.TlsCertificate.new_from_pkcs12` / `new_from_pem`; a
  wrong password is `G_TLS_ERROR_BAD_CERTIFICATE_PASSWORD`, shown on the
  password row.
- Every request sets it with `soup_message_set_tls_client_certificate`
  before sending[^soup-cert], so libsoup presents it when the server
  asks, the local address included.
- **Only to the host the app asked.** A redirect to another host gets
  the certificate only if that host is in `Client.certificate_hosts`
  (lower-case host names, empty by default). Otherwise an answer nobody
  signed for, e.g. from a plain `http` local address on a strange
  network, could make the app identify itself to a host of its choosing.
  Apps set it to the hosts of both addresses plus the user's other
  certificate hosts:
  `proxy_login.certificate_hosts(remote, extra) | proxy_login.certificate_hosts(local)`;
  `ConnectionForm` does so for its own client. When a host outside the
  list asks for the certificate, the request ends as `proxy-login` for
  the address the app asked, so the login window opens (it has its own
  host list). Test `test_client_certificate_stays_with_the_requested_host`.
- **Missing certificate**, recognised in three forms: GIO's
  `CERTIFICATE_REQUIRED`; with TLS 1.3 a received alert "Certificate is
  required" (the handshake completes before the server checks); and
  nginx's HTTP 400 page "No required SSL certificate was sent". All
  become `certificate-required`, and the form marks the certificate row.
- The server certificate is checked against the system's CAs; a private
  CA is not supported yet (Ephyra's follow-up issue).
- **About one valid PKCS #12 file in 256 is refused** (glib-networking
  2.80.0 with GnuTLS 3.8.3, Ubuntu 24.04; issue #69).
  `Gio.TlsCertificate.new_from_pkcs12` sets the data before the
  password, and glib-networking parses the file at once with an empty
  password. Normally GnuTLS answers "Decryption has failed" and
  glib-networking waits for the password. When the wrong key decrypts to
  valid padding by chance, GnuTLS answers "ASN1 parser: Error in TAG"
  instead, which stays the final error (`G_TLS_ERROR_BAD_CERTIFICATE`),
  so `tls.load` says "Not a certificate file" although the password is
  right. Measured: 2 of 400 files from `openssl pkcs12 -export` (OpenSSL
  3.0.13); for both, `gnutls_pkcs12_simple_parse` with the right
  password succeeds and with `""` returns the ASN.1 error; the same key
  and certificate exported again load. `testing.make_pki()` therefore
  exports `client.p12` again until GLib reads it: a test session that
  got such a file failed in every test using it (nexumia-de/nauta#59,
  five failures in one CI run, green on the re-run).
  Users' files cannot be re-exported by the toolkit, so `tls.load` says
  "The certificate file could not be read. Export it again and try once
  more." when GLib refuses a file that starts like PKCS #12 (version 3,
  then a PKCS #7 content type; only these bytes are checked). The error
  text cannot decide it: GnuTLS's "Error in TAG" is translated (German
  "Fehler in TAG") and is also the answer for a DER certificate or key,
  a photo or an empty file, which keep "Not a certificate file". A
  PKCS #12 file refused for another reason (damaged, no key in it) gets
  the same advice. When the form's check fails on the certificate, the
  reason is shown under the Server group and the certificate row is
  marked ([form messages](#form-messages)).
  Tests `tests/lib/test_tls.py`, `test_connection_form.py`; checked with
  a real refused file. The owner chose this on 2026-12-05 instead of parsing
  PKCS #12 in the toolkit.
  glib-networking 2.90.1 is not fixed (`maybe_import_pkcs12` in
  `tls/gnutls/gtlscertificate-gnutls.c` clears the stored error after a
  later success only when it is `BAD_CERTIFICATE_PASSWORD`)[^glib-networking-p12]; the fix to
  suggest upstream: clear any earlier `construct_error` after a
  successful import. Once the GNOME runtime has it, the message can go.

# Addresses in log lines

No log line or error message holds a query, user info or the proxy
secret: `HttpError` "Invalid address" and the router's probe lines show
`page_url()`, the proxy and `Media` pass their text through `redact()`.
Tests `test_invalid_address_error_has_no_query_and_no_user_info`,
`test_router_log_has_no_user_info_and_no_query`,
`test_proxy_error_log_has_no_secret_and_no_query` and
`test_gstreamer_error_log_has_no_secret_and_no_query`.

# Sessions and the main loop (`http`)

libsoup closes a connection that was idle for 60 s from a timer. It
attaches the timer to the main context that is the thread's default when
the session is made; in a worker thread without one that is the
application's. So the main loop closed connections of a worker's session
while the worker was using or freeing them: a crash in either thread
(nexumia-de/nauta#153, libsoup 3.4.4: `idle_timeout` in
`soup-connection.c` on the main thread, `soup_session_send` in the
worker).

- `Client._session()` makes the session with a main context of its own
  and runs that context only before a request, in the worker. A
  connection idle for too long is closed there, before it could be used
  again. In a thread that sends nothing more it stays open until the
  server closes it or the thread ends.
- That context is not the thread's default during a request: libsoup
  asserts that a stream is closed under the same default context as it
  was opened, and `open()` returns before that.
- Tested (`tests/lib/test_http_threads.py`): the main loop leaves an idle
  connection alone, the worker replaces it, one in time is used again, a
  stream can be closed after `open()` returned, half way too. With 40
  threads and the timer at 1 s the old code crashed in 3 of 3 runs within
  seconds, the new one in 0 of 3 (40 s each).
- Checked by hand over TLS against nginx, with HTTP/2 and with HTTP/1.1
  (30 threads that also end, `GET`, `POST` and streams, timer at 1 s,
  25 s each): the old code aborts with libsoup 3.4.4, the new one runs
  without an error with 3.4.4, 3.6.6 and 3.8.0, which attach the timer
  the same way. Not tested: the phone.

# The client certificate and the main loop (`http`)

When a server asks for the client certificate, GnuTLS's handshake thread
asks libsoup through a `GTlsInteraction`, and GLib answers that on the
main context that was the thread's default when the connection was made:
in a worker the application's (nexumia-de/vestigia#94, libsoup 3.4.4;
`g_tls_interaction_invoke_request_certificate` in GLib). So

- while the main loop runs, the request waited until it was idle enough
  to answer;
- while none runs (a test between two steps; in an app after its main
  loop ended, with a request under way) the handshake thread took the
  context and ran the app's timers and redraws itself: GTK aborted or
  hung.

`http._before_handshake()` gives each new TLS connection its certificate,
or none, before the handshake and takes the interaction away, so nobody
is asked. A missing certificate is still `CERTIFICATE_REQUIRED`.

- Tested (`tests/lib/test_http_certificate_thread.py`): a request ends
  while the main loop is busy; the application's sources never run on
  another thread, with and without a certificate; a stream works.
- Vestigia's certificate tests, repeated 10 times per process, four
  processes at a time: 6 of 8 processes hung before, 0 of 20 after.
- Checked by hand against nginx 1.24 with the main context held: HTTP/2
  and 1.1, TLS 1.2 and 1.3, certificate required and optional. Not
  tested: the phone, libsoup newer than 3.4.4 (3.6.6 and 3.8.0 have the
  same code in `soup-connection.c`).

# A changed client certificate (`http`)

A certificate that is chosen, removed or replaced counts from the next
request on (issue
[#210](https://github.com/nexumia-de/phosh-toolkit/issues/210)). Two
things brought the old one back, both seen with nginx 1.24, libsoup 3.4.4
and glib-networking 2.80.0:

- **TLS 1.3 session tickets.** glib-networking keeps them per process for
  10 minutes under the server's name and a hash of the client
  certificate[^glib-networking-session], but takes the hash when the
  connection is made, before libsoup or `http._before_handshake()` sets
  the certificate. So connections with and without one shared tickets,
  also between two `Client`s: a removed certificate was still accepted,
  and one chosen after a refused request was still "required".
  `_before_handshake()` now switches `session-resumption-enabled` off for
  every connection. Up to 2.90.1 the property only stops tickets from
  being stored, not from being used; that is enough as long as all
  connections to the server in the process come from `http.Client`. An
  app with a `Soup.Session` of its own to the same server (Nauta's sync
  WebSocket) has to switch the property off there too, in the
  message's `network-event` at `TLS_HANDSHAKING`; otherwise its ticket
  brings the old certificate back (seen with nginx).
- **Open connections.** libsoup reuses one whatever certificate it was
  made with. `Client._session()` starts a new session in a thread when
  `Client.certificate` is another one (the same file loaded again is
  not, the same certificate with another chain is). A stream that is
  still open keeps the old session until it is closed. A request uses
  the certificate its session was taken with for every hop, so a change
  half way through leaves no connection of the other one behind.

Cost: a full handshake per new connection. It needs no more round trips
than a resumed one in TLS 1.3, only the certificates and signatures: with
nginx on the same machine 5.0 instead of 3.5 ms per connection (P-256
keys, 300 connections). Requests on an open connection cost nothing.

- Tested (`tests/lib/test_http_certificate_change.py`): chosen, removed
  and replaced, with a new client and the same one, and during a request
  (simulated between taking the session and sending, no real race); a
  stream survives the change. The tests of a new client fail without the
  fix when run one at a time; in one process, tickets left by an earlier
  test's server can hide it.
- Checked by hand against nginx: HTTP/2 and 1.1, TLS 1.2 and 1.3,
  certificate required and optional; 12 threads with open streams while
  the certificate changed every 20 ms, 15 s each, without an error. Not
  tested: the phone, newer versions of libsoup and glib-networking. Not
  covered: a change of `certificate_hosts` alone, which leaves open
  connections as they are, and a host that is asked both directly and
  through a redirect that withholds the certificate: libsoup may use one
  connection for both.

# Answers and errors (`http_headers`, `http`)

`Response.headers`, `HttpError.headers` and the headers from
`Client.open()` are a `Headers`: read as a dict, each name as the server
wrote it with its last value; `get_all(name)` gives every value (several
`Set-Cookie`), `get_one(name, default="")` the last one. Use these two
for a lookup: they ignore case, and HTTP/2 sends all names in lower case.
Values are never joined with commas, which a `Set-Cookie` date contains.

An `HttpError` with a `status` has the `headers` and `body` (bytes) of
that answer, for example:

```python
except HttpError as e:
    if e.status in (429, 503):
        pause = retry_after(e.headers, time.time())   # seconds, 0 without
    elif e.status == 422:
        reason = json.loads(e.body)["detail"]      # may be no JSON at all
```

- Without an answer (`network`, `tls`, `cancelled`) and for
  `proxy-login` from `Client` both are empty. Errors of the download
  engine have the headers only: it does not read the body of a refused
  answer.
- The message (`str(error)`) never contains them. They can hold cookies
  and personal data: do not log them.
- `http_headers.retry_after(headers, now)` reads `Retry-After`, seconds
  or an HTTP date. The toolkit's own retries wait at least that long, up
  to an hour ([downloads](downloads.md#queue-download_queue)).
- `request()` holds an answer in memory, at most `MAX_BODY` (64 MiB, or
  the argument `max_body`), counted after decompression: a server that
  never stops sending cannot use up the phone's memory. A longer answer
  is an `HttpError` of kind `server` with its status (e.g. `200`) and an
  empty `body`; of a longer error page `body` has the start and the
  error stays what it is. Files go through `open()`, which has no limit.

# Redirects (`redirects`, `http`)

`http.Client` follows redirects itself (`SOUP_MESSAGE_NO_REDIRECT`), up
to 20 hops, because libsoup keeps raw request headers on a redirect to
another host: the proxy cookie set as a `Cookie` header went along to
the new host (reproduced with libsoup 3.4.4, issue
nexumia-de/phosh-toolkit#45). For each hop:

- `cookies` and `proxy_auth` are looked up again for the hop's origin,
  so they reach only their own origin;
- the app's own headers stay within one origin; across origins only an
  allow-list goes along (`CROSS_ORIGIN_HEADERS`: `Accept`,
  `Accept-Encoding`, `Accept-Language`, `If-Range`, `Range`,
  `User-Agent`; the media proxy needs `If-Range` and
  `Accept-Encoding: identity` for a stream redirected to another host).
  Everything else is dropped: `Authorization`, Jellyfin's tokens, API
  keys, Nauta's `Origin` and `X-YouTube-Client-*`, and any header added
  later, until it is put on the list;
- which redirects are followed (as libsoup does): 301/302 for `GET` and
  `HEAD`, and for `POST` as `GET`; 303 for any method as `GET` (`HEAD`
  stays `HEAD`); 307/308 only for `GET` and `HEAD`. Every other case
  (`PUT`, `PATCH`, `DELETE` on 301/302/307/308, `POST` on 307/308) is
  handed to the caller unfollowed. The next hop never carries a body, so
  a body is never resent to a redirect target;
- a `Location` that is not `http(s)` is handed to the caller;
- from `https` to `http` no redirect is followed: an `HttpError` of kind
  `tls` says that the server redirects to an address without encryption
  (#284). The answer, and the address with its query, would be readable
  on the way. The cause is usually a reverse proxy that does not tell the
  server about `https` (`X-Forwarded-Proto`); it is fixed there. The
  other direction, `http` to `https`, is followed.

# Proxy login (`proxy_login`)

Many self-hosters put a login of the reverse proxy in front of their
servers (Pangolin's resource authentication, Authelia, Authentik,
oauth2-proxy, …). A browser keeps the proxy's session in a cookie; an app
has none, so the proxy answers instead of the server. Found with the
owner's Jellyfin on 2026-11-04: mutual TLS completed, then the public
`/System/Info/Public` answered `401`, `text/plain`, `Unauthorized`; with
the proxy login switched off everything worked (nexumia-de/phosh-toolkit#28).

- **Detection** (`http`, `router`): a web page where JSON was asked for
  (`Accept: application/json`, the usual redirect to a login page), or a
  `401`/`403` on the probe, which needs no credentials, so only a proxy
  refuses it, becomes `HttpError` kind `proxy-login` with the address to
  open. A `401` on any other call is checked with the probe: if the probe
  is refused too, the proxy's session ran out (signal `proxy-login`, no
  sign-out); if the probe answers, the server rejected the credentials
  (`unauthorized()`).
- **Login** (`make_page`, `sign_in`): an `AdwNavigationPage` with a
  WebKitGTK 6 web view in an ephemeral network session opens the
  refused address without user info, query and fragment (`page_url`,
  `start_url`; a query can carry tokens, and the proxy passes the address
  on to its identity provider), or the server's address if the refused
  one is on another origin. WebKit's client-certificate request is
  answered with the app's certificate only for the server's host and the
  hosts in `certificate_hosts_extra` (e.g. an identity provider behind
  the same mutual TLS); other hosts get none, so mutual TLS works there
  without handing the certificate to every host on the way (tests
  `test_web_view_gives_no_certificate_to_another_host`,
  `test_web_view_gives_the_certificate_to_extra_hosts`: a login page on
  `localhost` redirects to a mutual-TLS host `127.0.0.1`). The extra
  hosts are `account.certificate_hosts`, edited in the connection form
  (below); apps pass the same list to `sign_in()`, or a login whose
  identity provider is on another host behind the same mutual TLS
  fails: nexumia-de/ephyra#33, nexumia-de/nauta#45. After each page load the
  cookies for the server's origin are tried with the app's probe in a
  separate client; once the server answers, the page reports them. An
  answer that comes after the user went back is dropped, also while the
  page still slides out: it would pop the page below and sign in after
  the caller reported that nobody did (#278, tests
  `test_an_answer_after_going_back_is_dropped`,
  `test_back_during_the_proxy_login_check_reports_once`).
- **Session**: `CookieJar` keeps `{origin: "name=value; …"}` in the app's
  keyring (kind `proxy-cookies`); `http.Client.cookies` sends them only to
  that origin, also for the media proxy's upstream requests. `sign_in()`
  uses new cookies at once and stores them in a worker (`jar.add()`), so
  they may not be in the jar yet when it calls `done()`
  ([why](#the-keyring-and-the-main-thread)).
- The connection form shows the login page when its check meets a proxy
  login and checks again afterwards; `apply()` stores the cookies. The
  page opens where the form is: as a subpage of the
  `Adw.PreferencesDialog` the form's groups are in (the Connection page
  of the preferences), otherwise on `window.nav` (the first-run page);
  on `window.nav` it would open behind the dialog (#102, test
  `test_proxy_login_opens_in_the_preferences_dialog`). It
  also owns the hosts: "Other Certificate Hosts" (an expander in the
  server group, shown while a certificate is chosen or saved) is filled
  from `account.certificate_hosts`, parsed with `parse_hosts()` (commas
  or spaces, addresses reduced to their host, lower case), passed to
  `make_page` and written back by `apply()`, so the first connect from
  the setup page works too (#52, test
  `test_proxy_login_gets_the_other_certificate_hosts`;
  [decision](decisions/certificate-hosts-in-form.md)). Apps add
  `certificate_hosts: list` to their account settings; an account
  without it starts with an empty field. Apps
  connect the router's `proxy-login` signal to `sign_in()`, so an expired
  session opens the login page again.
- Not covered yet: static access-token headers (Pangolin's access
  tokens go into URLs, which the apps never do).

## Play cache hook (`MediaProxy(tee=…)`)

The proxy is the only place that sees the bytes of a played song, so an
app that keeps played songs on the phone asks it for them instead of
fetching the song a second time. `tee(path, status, headers)` is called
for each answer to a whole file: a `200` with `Content-Length`, or a
`206` whose `Content-Range` is `0-<last>/<total>` and equals the length.
Partial answers (a seek into the middle) and answers without a length
are never offered. `path` is the server path without the proxy secret,
`headers` the response headers passed on to the player. It returns a
sink or `None` (not wanted). The sink gets every forwarded chunk as
`write(bytes)`, then `finish()` once the whole body went to the player,
else `abort()` (player stopped or seeked, `reroute()`, upstream error,
short body). A sink that raises is aborted and playback goes on. The
sink writes `*.part` and renames on `finish()`; the app decides what to
keep and counts it against its cache size. Off by default; apps without
the hook behave as before (tests: `tests/lib/test_proxy_tee.py`).

Threads: `tee` and every sink call run on the proxy's request thread,
not on the GTK main loop, so a sink must not touch widgets (use
`GLib.idle_add`). Two requests for the same `path` can be live at once
(for example the player and a second element), and each gets its own
sink, so the part file names must be unique per sink. `write()` is
synchronous: slow disk I/O delays the stream to the player, so keep it a
plain file write.

## HTTP Basic auth at the proxy (`ProxyCredentials`)

A login page every 30 days (Pangolin's default `resource_session_length_hours`
720) is too often for the owner, so a proxy that takes HTTP Basic auth
can be signed in once for good
([decision](decisions/proxy-basic-auth.md)). Pangolin calls this
"header authentication" (per resource: user name and password, stored as
a hash)[^pangolin-header]:

- **Pangolin**: a valid `Authorization: Basic …` header lets the request
  through without a session, alongside Platform SSO (browsers keep
  their SSO login). With "extended compatibility" a request without it
  gets `401` with `WWW-Authenticate: Basic realm="pangolin"`, but **only
  when Platform SSO is off**; with SSO on (the owner's setup) it gets the
  usual redirect to the login page, so the app shows the web view and the
  user opens "Proxy Login" by hand. Set in a resource policy, header
  auth replaces the resources' own: one pair for every resource of that
  policy (`effectivePolicyHeaderAuth ?? resourceHeaderAuth`); separate
  pairs need separate policies. Pangolin's mTLS ("Client Certificate
  (mTLS)") is a Traefik TLS option (`clientAuthType:
  RequireAndVerifyClientCert` with the policy's CAs), checked in the
  handshake before and in addition to these methods. Pangolin's Traefik
  plugin Badger **passes the `Authorization` header on to the server**
  (it removes only its own headers and session cookie)[^badger].
- **So the server must not use `Authorization` itself.** Navidrome's
  Subsonic API and MeTube don't (Nauta: credentials in the body). Jellyfin
  does: it reads its token from `Authorization` and looks at
  `X-Emby-Authorization`/`X-Emby-Token` only when that header is empty
  **and** "EnableLegacyAuthorization" is on (off by default)[^jellyfin-auth].
  Ephyra therefore does not offer it.
- `http.Client.proxy_auth` is `{origin: "Basic …"}` like `cookies`: sent
  only to that origin (the remote address), also for the media proxy;
  an `Authorization` header the app sets itself wins.
- `HttpError.challenge` keeps a 401's `WWW-Authenticate`;
  `wants_basic` is true for Basic. The router keeps the last proxy-login
  error in `proxy_error`; `proxy_login.sign_in(…, on_basic=…)` opens no
  web page for a Basic challenge (WebKit would only show its own
  dialog) and calls `on_basic()`, so the app points to its form.
- `ProxyCredentials(keyring)` keeps `{origin: {"user", "password"}}` in
  one secret (kind `proxy-credentials`); `headers()` gives
  `Client.proxy_auth`.
- `ConnectionForm(…, proxy_basic=True)` adds the expander row "Proxy
  Login" (user name, password) to the Server group. On a Basic
  challenge it expands, marks both rows and says so; `apply()` keeps the
  credentials for the remote address and forgets those of an old one.

Use a user name and password made for this only (random, from the
password manager), never a real login; on a lost device change them in
Pangolin and block its client certificate.

WebKitGTK 6 is part of `org.gnome.Platform//51` (`WebKit-6.0.typelib`,
checked in the local runtime); on Ubuntu hosts `gir1.2-webkit-6.0`.
Outside Flatpak WebKit sandboxes its web processes with bubblewrap and
aborts the whole process if that fails. Ubuntu 24.04 restricts the user
namespaces it needs (AppArmor): the web view tests skip on such a host
(`testing.webkit_sandbox_works()`). On GitHub's runners the self-test
allows them first, so these tests run in CI
([skipped tests](check-command.md#skipped-tests)).

# Connection form (`connection_form`)

`ConnectionForm` builds the "Server" group (address, client certificate,
certificate password) and the "Home Network" group (local address, home
Wi-Fi list with "Add Current Wi-Fi"). Apps use it on their first-run
page and in the preferences. `check(done)` validates the addresses,
loads the certificate and probes both addresses; `apply(account, done)`
writes the addresses and keeps or deletes the certificate.
The form owns its parts: `certificate_rows`, `home_networks`
(`form.home_networks`; `form.networks`, `add_current`, `add_named` and
`network_rows` stay as properties) and `connection_check` (the check and
the proxy's login page). `connection_check` reaches the form only
through its rows and the public methods `address_message()`,
`new_client()`, `show_proxy_login()` and `page_stack()`; their former
names with a leading underscore still work. The account
object needs `remote_url`, `local_url`, `home_networks` and
`certificate`.

An address with a user name or password (`https://user:pw@host`) is
refused (`route.normalize`): it would be saved in the account file and
shown in the form. `apply()` forgets the proxy's Basic credentials and
session cookies of every origin that is no longer the remote or local
address, also when the remote address is only cleared.

## The keyring and the main thread

A locked keyring answers only after its unlock prompt, and a call on the
main thread freezes the window until then (#279). The form therefore
reads and writes the keyring in a worker:

- It shows at once and fills itself when the keyring has answered: the
  certificate's subtitle ("Saved" until then), the proxy login and the
  cookies. What the person typed or removed meanwhile stays. The reads
  follow one another, since each may open a prompt. `form.reading.arrived`
  says whether all came; `form.reading.then(callback)` waits for it.
- `check(done)` waits for that answer and then returns `True`, also when
  the error of the saved certificate is only shown later; `done(None,
  None)` follows. Wrong addresses and a wrong chosen file still return
  `False` at once. A saved certificate that could not be read (prompt
  dismissed) is read again by the next check.
- `apply(account, done)` writes in a worker and calls `done(error)` on the
  main loop. `account.certificate` is set by then, so the app saves the
  account and loads the certificate and the proxy's login in `done`, not
  after `apply()`.
- `apply(account)` without `done` **still blocks**: callers from before
  read the keyring right after it. New code passes `done`.
- A form that is gone when the answer comes is not filled and not kept;
  a waiting `check()` or `apply()` keeps it.

## What the keyring did not tell

After a dismissed unlock prompt the form's Proxy Login is empty and its
cookies are missing, although the keyring may have both. Saving that as
"forget" deleted them when the keyring answered again (#297). So:

- `apply()` leaves cookies and login that could not be read as they are.
  A typed user name still replaces the login of the remote address (a
  password alone is no login), and a sign-in on the proxy's page is added
  to the cookies. The form asks `CookieJar.read()` and
  `ProxyCredentials.read(url)`, which tell "none" from "unknown".
- This also holds when the address changed: the login of the old one
  then stays in the keyring, sent nowhere else, since the person never
  saw it. Once the login was read or typed, saving removes it as usual.
- `ProxyCredentials.set()` and `CookieJar.add()` change one origin of a
  secret that holds all. When the others can't be read, the change is
  kept in memory (`Keyring.update_object()`): it counts for this session,
  `session_only(kind)` is true, and the next change the keyring answers
  stores it too. Nothing in the keyring is overwritten.

Tests `tests/lib/test_keyring_object.py` and the "unread" cases of
`tests/lib/test_keyring_worker.py`, with a stand-in keyring.

## Other users of the keyring

`UploadForm` does the same with its login
([form part](uploads.md#form-part-upload_form)), and
`proxy_login.sign_in()` stores the cookies in a worker (#286).

Tests `tests/lib/test_keyring_worker.py` and
`tests/lib/test_upload_keyring.py`, with a keyring that refuses the main
thread and can be held back like a prompt
(`tests/lib/prompting_keyring.py`); no real prompt was tested.

## Form messages

The form shows no toasts. A toast is one line: at 360 px "Could not
connect to 127.0.0.1: C…" lost its reason, and the certificate and proxy
explanations lost their instruction; it also went away while the person
was still typing the fix (nexumia-de/ephyra#50). Instead `check()` puts
the whole reason in a `FormMessage` under the group it concerns, a
`GtkLabel` with `caption` and `error` that wraps (also inside long host
names), and marks the row with `error`:

| Error | Group | Row |
|---|---|---|
| No or invalid address, server does not answer | Server (Home Network if only the local address is set or wrong) | Server Address (Local Address) |
| Certificate file unreadable or refused | Server | Client Certificate |
| Certificate password needed or wrong | Server | Certificate Password |
| Proxy asks for HTTP Basic | Server | Proxy Login and its two fields |

The local address not answering while the remote one does is a note
(`dim-label`, not an error) under Home Network. A message stays until
the person edits a field of the form, chooses or removes a certificate,
or checks again; the form's own rewrites (the normalized address, the
host list in `apply()`) do not clear it. The line is announced to screen
readers (a label that appears is not read out, a toast is) and scrolled
into view, since the button that failed is below the groups and the
Server group is often scrolled away on a phone. For the proxy's own
login the form opens "Sign In to the Proxy" without a message; when the
person goes back without signing in, the form says the proxy asks for its
own login and calls `done(None, None)`, also when the app replaces its
pages meanwhile (it waits until the page has no parent; `hidden` comes
while the page is still in the view). When both addresses are set and
the check fails, both rows are marked: both failed, or they are
different servers.
A first-run page that moves on after a successful `check()` hides the
Home Network note with the form; it shows `form.home_message.text` on the
next page itself (Ephyra and Nauta: the Sign In page). Apps put
their own errors about the address (Ephyra: "That is a different
server") into `form.server_message.show(text, form.remote)`, and can use
`FormMessage` on their own forms, such as a sign-in page; toasts stay for
short confirmations. The `toast` argument of `ConnectionForm` is ignored
and only kept for older callers. Tests `tests/lib/test_connection_form.py`
(messages, rows, clearing, the scroll into view, back from the proxy's
login).

# State headline (`headline`)

The headline of design rule [P1](design.md#page-composition) (#259). The
widget has the look and the accessible roles (the icon is decoration, the
title a heading); the app keeps its states with their icon, style class
and texts:

```python
from phosh_toolkit.headline import Headline

self.headline = Headline()
group = Adw.PreferencesGroup()
group.add(self.headline)
…
self.headline.set_state("dialog-warning-symbolic", "warning",
                        "Not Set Up", "Follow the steps below once")
```

- `set_state(icon, css_class, title, line="")` replaces the whole last
  state; without a line its label takes no room. `css_class` colours the
  icon (`accent`, `success`, `warning`, `error`, `dim-label`) or is
  `None`. Prefer `dim-label` to `dimmed`, which has no effect before
  libadwaita 1.7 (the CI host has 1.5).
- Texts are plain, not markup, and wrap inside long words and paths, so
  the headline never makes a page wider than 360 px.
- It is a vertical `GtkBox`: a button below the line is `append()`ed,
  margins are set by the app.
- `title` and `line` give the shown texts, for the app's tests.

Tests `tests/lib/test_headline.py`. Made from the headlines of Reperio
(`reperio/ui/hero.py`), Mirage (`mirage/setup_page.py`) and Party Games
(`linux/ludus/headline.py` in suitably/LocalGameGalaxy), which each have
an issue to adopt it.

# Media proxy and player (`proxy`, `media`)

GStreamer's HTTP source and HLS downloader can't present a client
certificate, and credentials must not sit in the URLs the player sees.
The player opens `http://127.0.0.1:<port>/<secret>/<server path>`:

- a `ThreadingHTTPServer` on 127.0.0.1, random port, random path secret
  (other local programs can't use it); its request log replaces the
  secret and every query with `…` (`redact`), since the secret is the
  relay's only guard; so do its error lines, the body of its 502
  answer and `Media`'s log lines (GStreamer's debug text of an HTTP
  error holds the whole URL). The secret is compared in constant time;
- the app's `forward(path)` returns the client, the upstream URL on the
  current route and the headers, so each app adds its own credentials
  (Jellyfin: `Authorization` header). A fourth item, a form body, sends
  the request up as `POST` with the credentials in the body (Subsonic's
  OpenSubsonic `formPost`), so they appear in no URL and no proxy log;
- `Range` and `If-Range` pass through (seeking), `Accept-Encoding:
  identity` keeps lengths right; without a length the answer ends by
  closing.
- `reroute()` cancels the running upstream reads; `follow(router)` does
  that whenever the router's address changes. `MediaProxy(connection.forward)`
  follows the router by itself (`forward` is a router method); apps
  need no extra call.

`Media` plays the proxy URL with `playbin3`. `Gtk.MediaFile` can't be
used in GTK 4.20 (GNOME 51): its GStreamer backend reads the URI through
GIO, and the Flatpak has no gvfs for `http://` (found with Ephyra on the
phone, 2026-11-04). `video=False` plays sound only.

- **Tracks** (`tracks.py`): the first video and the `audio_position`-th
  audio track in file order (None: the first) play. `select_audio(n)`
  switches while playing, without a restart. `Media` makes the first
  choice by answering `uridecodebin3`'s `select-stream` signal, and sends
  a `select-streams` event only to change it. Until #332 it sent the event
  for every stream collection, and GStreamer 1.28 could end the app with
  it: `handle_stream_switch()` in `decodebin3` asserts that every stream
  named still exists. A stream that ended before the input of another one
  was set up loses its own input (`gst_decodebin_input_unblock_streams()`,
  "Removing EOS'd stream") and is removed once it is played; an event
  handled after that aborts. So it takes a file with a stream short enough
  to be read completely during the start, and a main loop that is late.
  A long film whose streams all last was not seen to do it, also not with
  a track change after everything was read.
  A later event therefore waits (`update()`, every 250 ms) until every
  stream it names has an input in `decodebin3`. With HLS the demuxer
  chooses, not `decodebin3`: it gets the event for every collection, as
  before, and never reaches the assertion. Tried with GStreamer 1.28.6
  (GNOME 51 runtime, x86_64), 2027-01-01; not on a phone.
  No text stream is ever selected:
  playbin3 by itself shows the first embedded subtitle, and a subtitle
  file through its `suburi` made later selections hang ("Still have
  streams to activate", GStreamer 1.28.7; the audio switched in 2 of 8
  runs). Apps that show subtitles draw them (Ephyra).
  playbin3's `flags` have no `text` (`playbin.make()`), so `playsink`
  builds no overlay should playbin3 ever select an embedded subtitle: see
  the first deadlock below.
- `position_now()` reads the position from the pipeline, between the
  250 ms `timestamp` updates.
- **Jumps**: `seek()` goes to the key frame before the target, which is
  quick. With key frames further apart than the jump, that frame lies
  before the place the jump started from, and "Forward 10 Seconds" went
  back (x264's default is a key frame at least every 250 frames, 10.4 s
  at 24 fps; #322). With `video=True`, `Media` therefore looks where a
  jump landed (`_check_jump()`, at the latest at the next 250 ms update)
  and repeats one that was to go forward and ended before its start with
  the `ACCURATE` flag, which decodes from the key frame to the target.
  How long that takes on the phone with a large film is not measured;
  other jumps cost what they did. Two alternatives were left out:
  `SNAP_AFTER` is quick but jumps far past the target (from 1 to 5 s
  landed at 13.0), and `ACCURATE` for every jump would make all of them
  decode. `timestamp` stays on the target until the jump landed. A jump
  made while another is on its way counts as started from that one's
  target. Sound only (`video=False`) is never repeated: an exact jump in
  a song without an index can read the file from its beginning.
  Checked by hand with GStreamer 1.24.2 and a 40 s H.264 clip with a key
  frame every 12.8 s, as MP4 and as HLS: from 1 to 11 s landed at 11.0,
  from 5 to 15 s at 12.8 (2027-01-01).
- **Starting**: before the first play or pause `Media` takes the pipeline
  to READY and playbin3's `decodebin3` to PAUSED. `uridecodebin3` starts
  the source before `decodebin3` (GStreamer 1.24.2; the code is the same
  in 1.28.7), and data that arrived in between was refused as flushing:
  the source stopped for good and the song never started, without an
  error. With a local FLAC file on a busy machine (GStreamer 1.24.2) 66
  of 1510 starts got stuck, with the fix 0 of 34736. Not measured on a
  phone or with 1.28 (nexumia-de/nauta#156).
- **Three deadlocks at `stop()`** froze the app for good: two found with
  a debug build of GStreamer 1.24.2 (#211), the third with the GNOME 51
  runtime's 1.28.6 (#314). None was seen on a phone. All are avoided in
  `playbin.py`:
  - *A paused video with an embedded subtitle.* When `Media` deselected
    the subtitle, `playsink` removed its overlay on a streaming thread
    (`gst_play_sink_do_reconfigure`), holding its lock and waiting for
    the video thread inside the overlay. That one waits for the paused
    sink, and `set_state(READY)` in `stop()` waits for the lock. Without
    the `text` flag there is no overlay to remove. With a file with a
    subtitle, paused and stopped in a loop, 3 of 3 runs hung within the
    first four players before, and none of 120 players after.
  - *A stop right after the start.* `urisourcebin`'s typefind thread
    takes the bin's state lock to add its parser (`type_found`);
    `set_state(READY)` holds that lock and waits for the thread.
    `shut_down()` therefore first waits for a start that is still
    running, without a lock, at most 200 ms: a start that takes longer
    (a slow server) is cut off, and the main loop stands still that
    long. Starting and stopping a local file at once in a loop hung in
    15 of 15 runs before, 12 of them within 100 players; after it, in
    none of 8 runs with 200 to 550 players each.
  - *A stop while the video sink is being set up.* `gtk4paintablesink`
    (gst-plugin-gtk4 0.15.2) asks the main thread for the display on its
    way from NULL to READY and waits for the answer. `playsink` makes
    that step on a streaming thread while it holds its lock
    (`gst_play_sink_do_reconfigure`), and `set_state(READY)` in `stop()`
    waits for that lock on the main thread. The 200 ms do not help: the
    main loop stands still meanwhile. `Media` therefore takes the video
    sink to READY itself, on the main thread, before the first play or
    pause (`playbin.ready_video_sink()`); `playsink` then finds it
    READY and asks nothing. With the real sink in the runtime a loop of
    players stopped 0 to 38 ms after the start hung before, and none of
    40 after. Only video is affected: with `video=False` the sink asks
    nobody.
- **Stopping**: nothing to pass: `Media` finds the serving `MediaProxy`
  whose URLs its `uri` is one of (`proxy.find()`, a weak registry that
  `start()` fills and `stop()` empties). `Media(url, proxy=proxy)` still
  overrides it. `stop()` then calls `proxy.end_streams(prefix)`: it cuts
  the player's requests, also one still waiting for the server's
  headers (the proxy registers its cancellable before `client.open`,
  which takes it), closes the connections and waits for the handlers.
  The player's requests are those whose server path starts with the
  playlist's folder when the player plays a playlist (`.m3u8`, `.m3u`,
  `.mpd`, with or without a query, as Jellyfin's transcoded
  `master.m3u8?…`: the segments lie below it), else with the player's
  file (path and query, a single stream); other players on the same
  proxy keep playing. `end_streams()` without prefix cuts all.
  Then `stop()` waits 30 ms before the pipeline goes READY (at most 1 s
  for it, also without a proxy), NULL. Without that, a pipeline
  stopped with an HTTP request in flight segfaulted in libsoup
  (`g_input_stream_close` in souphttpsrc's thread, libsoup 3.4.4,
  GStreamer 1.24.2): 5 of 40 runs of 150 stops in a test loop, also with
  READY first and a wait for it; 0 of 64 with the streams closed and the
  30 ms, and 0 of 32 with the proxy found by itself. `stop()` takes at
  least 30 ms with a proxy (nexumia-de/nauta#108,
  nexumia-de/phosh-toolkit#119). A route that is not a `MediaProxy`
  gets no protection.
- `stop()` releases the pipeline and the paintable on the main thread:
  gtk4paintablesink aborts the process when the garbage collector frees
  it on another thread, e.g. one of the proxy's (Ephyra, 2026-11-04).
  After `stop()` the object does nothing more.
- Tested (`tests/lib/test_media.py`): the German of two audio tracks
  plays, no subtitle, switching to English without a restart; stop()
  then a release on another thread. `tests/lib/test_media_jumps.py`:
  where jumps land in a file with a key frame every 12.8 s, with fake
  sinks, so neither the real video sink nor the decoding time.
  `tests/lib/test_tracks.py`: which streams play, and the abort of #332
  (only with GStreamer 1.28, [how](runtime-tests.md#the-toolkits-own-tests)).
  `tests/lib/test_playbin.py`: the three deadlocks, each in a process of
  its own; the third with a stand-in for gtk4paintablesink, which Ubuntu
  24.04 does not have.

# Own location (`location`)

`Location(distance_m, accuracy=Xdp.LocationAccuracy.EXACT)` wraps the
XDG location portal through libportal (`Xdp`, `XdpGtk4`, both in
`org.gnome.Platform`); GeoClue answers behind it, inside and outside the
Flatpak, with no extra permission in the manifest. Moved out of Cirro
when Vestigia needed the same (issue 22).

- `start(window)` asks for fixes; the window is the parent of the
  portal's permission dialog. `stop()` ends them; `running` tells.
- `changed(latitude, longitude, accuracy in m)` on every fix, also kept
  in `fix`; `failed(message)` when the portal is missing or the user
  refuses. After a failure `start()` can be called again.
- `distance_m` is the portal's distance threshold and has no default:
  Cirro passes 200 (finer steps do not matter on a 1 km radar grid), a
  tracking app the distance its server filters by; 0 reports every fix.
- `EXACT` lets GeoClue use the phone's GNSS; the coarser levels rely on
  Wi-Fi and cell lookups that are often unavailable.

Tests (`tests/lib/test_location.py`) use a stand-in portal; CI has no
GeoClue. A fix from the real portal on the phone is on the
[owner checks](owner-checks.md).

The map itself (`Shumate.SimpleMap`, OSM source, user agent,
attribution, scale) stays in the apps:
[decision](decisions/shared-flatpak-modules.md).

# What's New (`release_notes`)

The About dialog shows the notes of the newest release, the same text
GNOME Software shows, read from the installed metainfo. The release
workflow writes the `<release>` elements ([releases](releases.md)); the
nightly build gets a development release with the pending changelog
fragments. Moved out of Cirro (`cirro/metainfo.py`) when Ephyra needed
the same (nexumia-de/ephyra#7).

```python
from phosh_toolkit import release_notes

dialog = Adw.AboutDialog(application_name=…, version=…)
release_notes.add_to(dialog, APP_ID, source=SOURCE_METAINFO)
```

- `APP_ID` is the running app's id, so the nightly app
  (`<app id>.Devel`) reads its own file.
- `source` is the metainfo in the source tree, for a run without
  installation (`python3 -m app` from the checkout); leave it out if
  the app only runs installed.
- `add_to()` returns whether there were notes; without a file, a
  release or a description the dialog simply has no "What's New".
- `find(app_id, source)` looks in `metainfo/` of the system data
  directories (`/app/share` in a Flatpak); `newest(path)` returns
  `(version, markup)` with AppStream's `<p>`, `<ul>`, `<li>`, which
  `AdwAboutDialog` takes as it is.

## After an update (`whats_new`)

The About dialog is two taps deep and has only the newest release.
`whats_new` shows after an update what changed (#196):

```python
from phosh_toolkit import whats_new

# in the application's __init__, like feedback.install():
self.whats_new = whats_new.install(self, source=SOURCE_METAINFO)
# at the end of do_activate, after window.present():
self.whats_new.announce(window.toasts.add_toast)
# main menu, above About:
menu.append("What's New", "app.whats-new")
```

- **Toast** "Updated to 1.4" with the button *What's New*, once, on the
  first start of a newer version, and only when a missed release brings a
  feature (patch number 0, as `release.py` counts). None on a fresh
  install, after fixes only or without notes. An app that gets this module
  with an update knows no earlier version: its first toast comes with the
  update after that. With Large Text the version goes on a second line
  (#215), as one line is too long at 360 px; the toast then has a custom
  title and `get_title()` is empty. At the normal text size it is a plain
  title, which apps' tests can read.
- **Dialog** (`app.whats-new`): every release newer than the last version
  run, else the last five. A release shows its first three entries
  (`HIGHLIGHTS`; `release.py` writes features first, then improvements,
  then fixes) and the others behind the row *More Improvements and Fixes*
  with their number. The missed releases stay listed until the app ends.
- Call `announce()` only with a window on screen: a start in the
  background (autostart, a command) would use the toast up unseen. It
  may run on every activation; it does something once.
- The version is that of the newest `<release>` with notes, not the app's
  own constant. It is kept in `whats-new.json` in the app's data
  directory (`state` names another file), nothing leaves the phone.
- **Nightly app**: its development release has another version in every
  build, so the *text* is compared: a build with the same entries is not
  new, and the toast (only "Nightly 1.5": with "Updated to" the version
  is cut off at 360 px, #203) appears only when one of
  the three highlights is new and the pending fragments contain a
  feature. A new feature beyond the third entry gives no toast; it is in
  the dialog.
- **Language**: English, or the app's after `i18n.use(locale)`
  ([translations](translations.md)).
- `install()` is a call of its own because `add_to()` runs only when the
  user opens the About dialog, too late for a toast.

# Security notes

- At home the local address is often plain HTTP: credentials cross the
  home Wi-Fi unencrypted. Use an `https` local address if that matters.
- A Wi-Fi with the same name elsewhere makes the app try the local
  address there; a stranger's server fails the server id check, but one
  that fakes the public server answer could still receive credentials.
  Prefer an `https` local address, or leave the home list empty.
- Strict mode (`strict_local`) trusts the Wi-Fi name alone: a network
  with the same name gets the credentials.
- A typed `http://` is kept for the remote address too (some reach
  their server through a VPN). Then everything, credentials included,
  crosses the network unencrypted unless a tunnel encrypts it. The
  form neither refuses nor warns, on purpose
  ([decision](decisions/http-remote-address.md)).
- Errors are told apart by text where libsoup and GnuTLS give nothing
  better (`http.classify`, `is_certificate_page`): a server can choose
  which message the user sees, not what the app sends.
- The account file is mode 600; it holds addresses and user names, no
  secrets. Findings and fixes of the review:
  [security review](security-review.md).

# Verified (2026-11-04, cloud container, Ubuntu 24.04, libsoup 3.4.4, GLib 2.80, GStreamer 1.24)

`tests/lib/`: the client over real mutual TLS against a Python server
with certificates made by `openssl` (refused without, works with PKCS #12
and PEM), the nginx page, the route at home, away, with the local
server down and with a different server, retry after a network error,
401, strict mode, a proxy login (detected, signed in through the
web view over mutual TLS, cookies kept and sent, an expired proxy session
not taken for a server sign-out), the proxy with ranges through mutual TLS and with a
`POST` form body, a WAV played, paused,
seeked and ended through the proxy, the image cache, and the connection
form with real widgets under `xvfb-run`.

[^soup-cert]: libsoup 3, soup_message_set_tls_client_certificate
[^nm-dbus]: NetworkManager D-Bus API
[^glib-networking-p12]: glib-networking 2.90.1, gtlscertificate-gnutls.c
[^glib-networking-session]: glib-networking 2.80.0, gtlsconnection-base.c
