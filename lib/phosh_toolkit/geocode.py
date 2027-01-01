"""Place search and place names from a Nominatim server (OpenStreetMap
data), within the usage policy of the public one (docs/place-search.md):
at most one request per second, an identifying User-Agent, results
cached, no search as you type. No GTK, for worker threads. urllib, not
http.Client: a public service needs none of what that one is for
(docs/place-search.md, "Why urllib")."""
import http.client
import json
import locale
import logging
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

# The public instance, the built-in address of an app's services.Switch.
NOMINATIM_URL = "https://nominatim.openstreetmap.org/"
# Reverse lookups at zoom 14 (suburb) still list the town or city in the
# address, and reach villages that zoom 10 (city) skips.
REVERSE_ZOOM = 14
# The default name of a place: the first of these address fields.
NAME_FIELDS = ("city", "town", "village", "suburb", "municipality", "county")
SEARCH_LIMIT = 10
TIMEOUT = 20
# Usage policy: an absolute maximum of 1 request per second.
MIN_INTERVAL = 1.0
# Far above an answer with SEARCH_LIMIT places (some 10 KiB).
MAX_BYTES = 1024 * 1024
ATTRIBUTION = "Place names © OpenStreetMap contributors (ODbL)"

log = logging.getLogger("phosh_toolkit.geocode")

# The limit counts per app, not per Geocoder.
_lock = threading.Lock()
_last = -MIN_INTERVAL   # when the latest request starts or started


def _wait_for_turn():
    """Sleep until this thread may send its request. The lock is held only
    to take the next free second, not while waiting or asking: a server
    that does not answer holds up no other thread."""
    global _last
    with _lock:
        now = time.monotonic()
        _last = max(now, _last + MIN_INTERVAL)
        wait = _last - now
    if wait > 0:
        time.sleep(wait)


def language():
    """Preferred language for names, e.g. "de,en", from the locale."""
    try:
        code = locale.getlocale(locale.LC_MESSAGES)[0] or ""
    except ValueError:  # a locale name Python cannot parse
        code = ""
    code = code.split("_")[0]
    return f"{code},en" if code and code not in ("C", "en") else "en"


def place_name(result):
    """Default name from a reverse or search result: the first of
    NAME_FIELDS in its address, else its own name, else None."""
    if not isinstance(result, dict) or "error" in result:
        return None
    address = result.get("address") or {}
    for field in NAME_FIELDS:
        if address.get(field):
            return address[field]
    return result.get("name") or None


@dataclass(frozen=True)
class Result:
    name: str
    detail: str
    latitude: float
    longitude: float


def _title(item):
    """The name of a search result. A house has none of its own: its
    street and number, not the name of its town."""
    if item.get("name"):
        return item["name"]
    address = item.get("address") or {}
    if address.get("road") and address.get("house_number"):
        return f"{address['road']} {address['house_number']}"
    return place_name(item) or item["display_name"]


def results(data):
    """Search results from a /search answer; entries without a name or a
    position are left out."""
    found = []
    for item in data if isinstance(data, list) else []:
        try:
            name = _title(item)
            detail = item.get("display_name", "")
            if detail.startswith(f"{name}, "):
                detail = detail[len(name) + 2:]
            found.append(Result(name, detail, float(item["lat"]),
                                float(item["lon"])))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return found


class Geocoder:
    """`base_url()` returns the server's address and may raise OSError,
    e.g. `lambda: switch.url("nominatim")` (services.Switch). Every
    method blocks and raises OSError (services.ServiceOff when switched
    off, urllib.error.HTTPError when the server refuses) or ValueError on
    a bad answer; nothing is cached then."""

    def __init__(self, user_agent, base_url):
        self._user_agent = user_agent
        self._base_url = base_url
        self._searches = {}

    def reverse(self, latitude, longitude):
        """Default name for a position, or None where the server knows
        none (e.g. at sea)."""
        return place_name(self._get("reverse", {
            "lat": f"{latitude:.5f}", "lon": f"{longitude:.5f}",
            "zoom": REVERSE_ZOOM}))

    def search(self, query):
        """Places matching `query`, best first. Cached for the session.
        Call it only when the user asks (Enter), never per key press."""
        query = " ".join(query.split())
        if not query:
            return []
        key = (query.casefold(), language())
        if key not in self._searches:
            self._searches[key] = results(
                self._get("search", {"q": query, "limit": SEARCH_LIMIT}))
        return self._searches[key]

    def _get(self, path, params):
        """GET an endpoint as JSON, at most once per second across all
        threads."""
        url = self._base_url() + path + "?" + urllib.parse.urlencode({
            "format": "jsonv2", "addressdetails": 1,
            "accept-language": language(), **params})
        request = urllib.request.Request(
            url, headers={"User-Agent": self._user_agent})
        _wait_for_turn()
        try:
            with urllib.request.urlopen(request,
                                        timeout=TIMEOUT) as response:
                body = response.read(MAX_BYTES + 1)
        except http.client.HTTPException as error:
            # A cut-off or garbled answer: a bad answer, not a bug.
            raise ValueError(f"{path}: bad answer: {error}") from error
        if len(body) > MAX_BYTES:
            raise ValueError(f"{path}: bad answer: too large")
        # Never the query: it says where the user is or wants to go.
        log.debug("%s: %d bytes", path, len(body))
        try:
            return json.loads(body)
        except RecursionError as error:
            # Nested too deep: a bad answer like any other.
            raise ValueError(f"{path}: bad answer: {error}") from error
