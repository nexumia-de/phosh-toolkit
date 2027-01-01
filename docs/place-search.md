---
type: Concept
title: Place search and switchable services
description: Place names and search from Nominatim in the shared package - the usage policy and how the modules keep it, the switch file that moves or pauses a service without a release, the search dialog, how an app uses them.
tags: [shared-code, places, nominatim, openstreetmap, policy, services]
resource: ../lib/phosh_toolkit/geocode.py
generated: { by: claude-code/2.1.355, at: 2026-12-23T05:40:00Z }
sources:
  - id: nominatim-policy
    resource: https://operations.osmfoundation.org/policies/nominatim/
    title: OSMF, Nominatim Usage Policy (read live for Cirro on 2026-12-01)
  - id: cirro-switch
    resource: https://github.com/nexumia-de/cirro/blob/main/docs/decisions/service-switch.md
    title: "Cirro decision: Switch the Nominatim endpoint from a file in the repository"
  - id: cirro-data
    resource: https://github.com/nexumia-de/cirro/blob/main/docs/data-sources.md
    title: Cirro, data sources, section 9 (Nominatim answers and policy)
---

Three modules, moved out of Cirro when Mirage needed the same
(nexumia-de/mirage#20). Cirro uses them instead of its own copies since
nexumia-de/cirro#143.

| Module | GTK | What |
|---|---|---|
| `services` | no | `Switch(file_url, user_agent, app, defaults, env=None)`: base URLs of public services from a switch file; `url(name)`, `ServiceOff` |
| `geocode` | no | `Geocoder(user_agent, base_url)`: `search(query)`, `reverse(latitude, longitude)`; `Result`, `NOMINATIM_URL`, `ATTRIBUTION` |
| `place_search` | yes | `SearchDialog(geocoder, title=, placeholder=, hint=)`, signal `chosen(name, latitude, longitude)` |

# Usage policy

The public Nominatim server asks for the following[^nominatim-policy]
(checked for Cirro[^cirro-data]):

| Rule | Kept by |
|---|---|
| At most 1 request per second per application | `geocode`: one clock for all `Geocoder`s of the process; each request takes the next free second and is sent then, so one the server leaves hanging holds up no other |
| `User-Agent` that identifies the application | required argument, `<App>/<version> (+repo URL)` |
| No search as you type | `SearchDialog` asks only on Enter; never call `search()` from a `changed` handler |
| Cache results | `Geocoder` for the session; names from `reverse()` are the app's to store |
| No bulk or periodic requests | the app: `reverse()` only when a place is created or moved |
| Attribution (ODbL) | `SearchDialog` shows `ATTRIBUTION` with a link under the results; an app showing names from `reverse()` credits them itself |
| The service can be switched "at our request at any time", "without requiring a software update" | `services.Switch` |

# The switch file

Each app has its own file `data/services.json` on its `main` branch,
read from `raw.githubusercontent.com`, so that one app can be moved or
paused alone:

```json
{"nominatim": {"url": "https://nominatim.openstreetmap.org/", "off": false}}
```

- Read only right before a request to the service, at most once a day
  (age of the copy in `$XDG_CACHE_HOME/<app>/services.json`), after a
  failure at most once an hour. No request at start-up.
- Offline, on a server error, a cut-off answer or a malformed file the
  last good copy counts, else the built-in address. A missing entry, or a deleted file
  (`404`), gives the built-in address back.
- `"off": true` stops every request: `url()` raises `ServiceOff` (an
  `OSError`), and the dialog says the search is paused.
- To switch: edit the file on `main`; phones follow within a day of
  their next search. Why a file and not a server:
  Cirro's decision[^cirro-switch].
- The file may name any `https` host, not one of a list in the app
  (looked at again on 2027-01-01, #284). The switch is for the day the
  public server asks the project to leave, and the host to move to is not
  known before; a list would need the release the switch avoids. Who can
  change the file can push to the app's `main`, and so into its next
  release as well. The server gets no credentials, only the search text
  or position and the `User-Agent`.

# Use in an app

```python
SWITCH = services.Switch(
    f"https://raw.githubusercontent.com/{REPO}/main/data/services.json",
    USER_AGENT, "myapp", {"nominatim": geocode.NOMINATIM_URL},
    env={"nominatim": "MYAPP_NOMINATIM_URL"})
GEOCODER = geocode.Geocoder(USER_AGENT, lambda: SWITCH.url("nominatim"))

dialog = SearchDialog(GEOCODER)
dialog.connect("chosen", on_chosen)
dialog.present(window)
```

- Keep one `Geocoder` per app, or the session cache is lost with it.
- The environment variable is for tests and own servers: a base URL, or
  `off`.
- The manifest needs `--share=network`; the app's README names both
  hosts in its privacy section.
- A test in the app keeps `data/services.json` equal to the built-in
  address, so that a change to it is a deliberate switch.

A search result without a name of its own (a house) is titled with its
street and number. The log names the endpoint and the size of an answer,
never the query or a position. A cut-off answer from the server, or
one nested too deep to read or longer than 1 MiB, is a `ValueError` like any other bad
answer. A locale Python cannot read asks for English names. The
dialog drops the answer, and also the failure, of a search that a
newer one replaced.

# When a search fails

`SearchDialog` logs a warning to `phosh_toolkit.place_search` with the
cause: types and numbers only, never the text of an error, which may
contain the URL with the query.

| Log line `search failed: …` | What happened | Page says |
|---|---|---|
| `HTTPError 503` | the server refused, with this status | search service has a problem |
| `JSONDecodeError at 0 of 5120 characters` | an answer that is no JSON, e.g. an HTML page of a proxy; `0 of 0` is an empty one | search service has a problem |
| `ValueError from RemoteDisconnected` | the connection was closed without an answer | search service has a problem |
| `ValueError from IncompleteRead` | the answer was cut off | search service has a problem |
| `URLError from gaierror -2`, `TimeoutError` | no network, no DNS, no answer in time | check the internet connection |
| `ServiceOff` | paused by the switch file | search is paused |

**No automatic retry** (decided 2026-12-23, #162). About one search in
ten once failed in Cirro in the cloud container and worked right after,
without a trace of the cause; 30 more searches on 2026-12-23 all worked.
As long as no log shows a passing server error (`502`, `503`), a retry
would only hide the cause and send a busy public server more requests;
pressing Enter again does the same. Failures are not cached, so that
asks the server again. Look at this again when a log names the cause.

# Why `urllib` and not `http.Client`

`geocode` and `services` make their requests with Python's
`urllib.request`, not with the toolkit's `http.Client`
([shared connection](shared-connection.md)). Decided on 2027-01-01 to
keep it so:

- `http.Client` is for the user's own server: client certificate, proxy
  login, cookies, redirects that must not carry credentials away. A
  public service gets none of that, only a `User-Agent` and a timeout.
- Both modules import nothing from GLib, Gio or libsoup, so they run in
  any worker thread and in an app that does not need the other parts.
- Their failures are `OSError` (no network, `services.ServiceOff`) and
  `ValueError` (a bad answer), which `place_search` shows
  ([when a search fails](#when-a-search-fails)); they never become an
  `http.HttpError`.

A new module for a public service without sign-in follows these two; a
request to the user's server always goes through `http.Client`.

# Verified

2026-12-22, cloud container: tests `test_services.py`,
`test_geocode.py` and `test_place_search.py` with recorded answers and
a stand-in for the network; one live search each for a landmark and for
an address through `Geocoder` on `nominatim.openstreetmap.org`.
2026-12-23, same place: 30 live searches 2 s apart through `Geocoder`,
none failed. Not verified: a failure of the live server in the log, a
switch on a phone, and the policy page itself, which was last read for
Cirro on 2026-12-01.

[^nominatim-policy]: <https://operations.osmfoundation.org/policies/nominatim/>
[^cirro-switch]: <https://github.com/nexumia-de/cirro/blob/main/docs/decisions/service-switch.md>
[^cirro-data]: <https://github.com/nexumia-de/cirro/blob/main/docs/data-sources.md>
