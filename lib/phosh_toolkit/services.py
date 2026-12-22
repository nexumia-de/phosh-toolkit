"""Endpoints of public services that a project can switch without a
software update (docs/place-search.md): a small JSON file the project
controls names the base URL of each service or turns it off. The file is
read at most once a day, only right before a request to such a service;
the last good copy stays in the app's cache directory, the built-in
addresses are the fallback. No GTK, for worker threads."""
import http.client
import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from urllib.parse import urlsplit

from phosh_toolkit.settings import app_dir

# Fetched at most once a day; after a failure, tried again after an hour.
MAX_AGE = 24 * 3600
RETRY_AFTER = 3600
TIMEOUT = 5
MAX_BYTES = 16 * 1024

log = logging.getLogger("phosh_toolkit.services")


class ServiceOff(OSError):
    """The project switched the service off for now."""


@dataclass(frozen=True)
class Endpoint:
    url: str
    off: bool = False


def _base_url(url):
    return url if url.endswith("/") else url + "/"


def _is_https(url):
    parts = urlsplit(url)
    return parts.scheme == "https" and bool(parts.netloc)


def parse(data, defaults):
    """The entries of a switch file for the services in `defaults`
    ({name: Endpoint}), by name. A service missing from the file is
    missing here too; `url` may be left out (e.g. only `"off": true`).
    Raises ValueError for anything malformed, so that the caller keeps
    its last good copy."""
    if not isinstance(data, dict):
        raise ValueError("switch file is not an object")
    found = {}
    for name, default in defaults.items():
        if name not in data:
            continue
        entry = data[name]
        if not isinstance(entry, dict):
            raise ValueError(f"{name}: entry is not an object")
        url, off = entry.get("url", default.url), entry.get("off", False)
        if not isinstance(url, str) or not _is_https(url) \
                or not isinstance(off, bool):
            raise ValueError(f"{name}: needs an https url and a boolean off")
        found[name] = Endpoint(_base_url(url), off)
    return found


class Switch:
    """The current endpoints of an app's services. Safe to call from
    several threads.

    `file_url` is the switch file, `app` the name of the app's cache
    directory, `defaults` maps each service to its built-in base URL.
    `env` maps a service to an environment variable that overrides the
    file, for tests and own instances: a base URL, or "off"."""

    def __init__(self, file_url, user_agent, app, defaults, env=None):
        self.defaults = {name: Endpoint(_base_url(url))
                         for name, url in defaults.items()}
        self._file_url = file_url
        self._user_agent = user_agent
        self._app = app
        self._env = dict(env or {})
        self._lock = threading.Lock()
        self._endpoints = None
        self._retry_at = 0.0

    def cache_path(self):
        return app_dir("cache", self._app) / "services.json"

    def url(self, name):
        """Base URL of the service, ending with "/". Blocks for the
        switch file when that is due, so call it from a worker thread.
        Raises ServiceOff when the project switched the service off."""
        endpoint = self.endpoint(name)
        if endpoint.off:
            raise ServiceOff(f"{name} is switched off")
        return endpoint.url

    def endpoint(self, name):
        override = os.environ.get(self._env.get(name, ""), "").strip()
        if override == "off":
            return Endpoint(self.defaults[name].url, True)
        if override:
            return Endpoint(_base_url(override))
        with self._lock:
            path = self.cache_path()
            if self._endpoints is None:
                self._endpoints = self._read(path)
            if self._is_due(path):
                self._fetch(path)
            return self._endpoints.get(name, self.defaults[name])

    def _read(self, path):
        try:
            return parse(json.loads(path.read_text()), self.defaults)
        except (OSError, ValueError, RecursionError):
            return {}

    def _is_due(self, path):
        now = time.time()
        if now < self._retry_at:
            return False
        try:
            age = now - path.stat().st_mtime
        except OSError:
            return True
        # A copy from the future (the clock was wrong) is due as well.
        return not 0 <= age < MAX_AGE

    def _fetch(self, path):
        request = urllib.request.Request(
            self._file_url, headers={"User-Agent": self._user_agent})
        try:
            try:
                with urllib.request.urlopen(request,
                                            timeout=TIMEOUT) as response:
                    body = response.read(MAX_BYTES + 1)
            except urllib.error.HTTPError as error:
                # The file was deleted: every service gets its built-in
                # address back.
                if error.code != 404:
                    raise
                body = b"{}"
            if len(body) > MAX_BYTES:
                raise ValueError("switch file too large")
            endpoints = parse(json.loads(body), self.defaults)
        # http.client.HTTPException (a cut-off answer) is no OSError.
        except (OSError, ValueError, RecursionError,
                http.client.HTTPException) as error:
            # Keep the cached or built-in endpoints until the next try.
            log.info("service switch not loaded: %s", error)
            self._retry_at = time.time() + RETRY_AFTER
            return
        self._endpoints = endpoints
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            partial = path.with_suffix(".part")
            partial.write_bytes(body)
            partial.replace(path)
        except OSError as error:
            log.info("service switch not cached: %s", error)
            self._retry_at = time.time() + MAX_AGE
