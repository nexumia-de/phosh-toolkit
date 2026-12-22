"""The switch file for the endpoints of public services. The network is
a stand-in for urlopen."""
import http.client
import io
import json
import os
import urllib.error

import pytest

from phosh_toolkit import services
from phosh_toolkit.services import Endpoint, ServiceOff, Switch

FILE_URL = "https://files.example.org/services.json"
BUILT_IN = "https://built-in.example.org/"
OTHER = "https://other.example.org/"
AGENT = "MyApp/1.0 (+https://example.org)"
ENV = "MYAPP_GEOCODER_URL"


class Remote:
    """Stands in for urlopen; counts requests, checks the User-Agent."""

    def __init__(self, body=None, error=None):
        self.body, self.error, self.calls = body, error, 0

    def __call__(self, request, timeout):
        self.calls += 1
        assert request.get_header("User-agent") == AGENT
        assert request.full_url == FILE_URL
        if self.error:
            raise self.error
        return io.BytesIO(self.body)


def switch_file(url=OTHER, off=False):
    return json.dumps({"geocoder": {"url": url, "off": off}}).encode()


def new_switch():
    return Switch(FILE_URL, AGENT, "myapp", {"geocoder": BUILT_IN},
                  env={"geocoder": ENV})


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))
    monkeypatch.delenv(ENV, raising=False)
    path = tmp_path / "myapp" / "services.json"
    path.parent.mkdir()
    return path


@pytest.fixture
def remote(monkeypatch):
    def install(**kwargs):
        fake = Remote(**kwargs)
        monkeypatch.setattr(services.urllib.request, "urlopen", fake)
        return fake
    return install


def cached(path, body, age=None):
    path.write_bytes(body)
    if age is not None:
        then = services.time.time() - age
        os.utime(path, (then, then))


def test_file_switches_and_is_cached(path, remote):
    path.parent.rmdir()
    fake = remote(body=switch_file())
    switch = new_switch()
    assert switch.url("geocoder") == OTHER
    assert switch.url("geocoder") == OTHER
    # The next start reads the copy and does not fetch within a day.
    assert new_switch().url("geocoder") == OTHER
    assert fake.calls == 1


def test_fetched_again_after_a_day(path, remote):
    cached(path, switch_file(), age=services.MAX_AGE + 1)
    fake = remote(body=switch_file(url="https://new.example.org"))
    assert new_switch().url("geocoder") == "https://new.example.org/"
    assert fake.calls == 1


def test_a_copy_from_the_future_is_fetched_again(path, remote):
    cached(path, switch_file(), age=-365 * 24 * 3600)
    fake = remote(body=b"{}")
    assert new_switch().url("geocoder") == BUILT_IN
    assert fake.calls == 1


def test_offline_uses_the_built_in_address_and_retries(path, remote,
                                                       monkeypatch):
    fake = remote(error=OSError("offline"))
    switch = new_switch()
    assert switch.url("geocoder") == BUILT_IN
    assert switch.url("geocoder") == BUILT_IN
    assert fake.calls == 1
    now = services.time.time()
    monkeypatch.setattr(services.time, "time",
                        lambda: now + services.RETRY_AFTER + 1)
    switch.url("geocoder")
    assert fake.calls == 2


@pytest.mark.parametrize("error", [
    OSError("offline"),
    urllib.error.HTTPError(FILE_URL, 500, "error", {}, None),
    http.client.IncompleteRead(b'{"geo')])
def test_a_failure_keeps_the_last_good_copy(path, remote, error):
    cached(path, switch_file(), age=services.MAX_AGE + 1)
    fake = remote(error=error)
    switch = new_switch()
    assert switch.url("geocoder") == OTHER
    # Tried again only after RETRY_AFTER, not on every request.
    assert switch.url("geocoder") == OTHER and fake.calls == 1


@pytest.mark.parametrize("body", [
    b"not json",
    b"[]",
    b'{"geocoder": {"url": "http://plain.example/"}}',
    b'{"geocoder": {"url": "https://"}}',
    b'{"geocoder": {"off": "true"}}',
    b'{"geocoder": []}',
    b"[" * 8000 + b"]" * 8000,
    b" " * 20000,
])
def test_a_bad_file_changes_nothing(path, remote, body):
    remote(body=body)
    assert new_switch().url("geocoder") == BUILT_IN
    cached(path, switch_file(), age=services.MAX_AGE + 1)
    assert new_switch().url("geocoder") == OTHER
    assert path.read_bytes() == switch_file()


@pytest.mark.parametrize("answer", [
    {"body": b"{}"},
    {"error": urllib.error.HTTPError(FILE_URL, 404, "not found", {}, None)}])
def test_a_removed_entry_or_file_restores_the_built_in_address(
        path, remote, answer):
    cached(path, switch_file(off=True), age=services.MAX_AGE + 1)
    remote(**answer)
    assert new_switch().url("geocoder") == BUILT_IN
    assert json.loads(path.read_text()) == {}


def test_off_needs_no_url_and_raises(path, remote):
    remote(body=b'{"geocoder": {"off": true}}')
    switch = new_switch()
    assert switch.endpoint("geocoder") == Endpoint(BUILT_IN, True)
    with pytest.raises(ServiceOff):
        switch.url("geocoder")
    # Callers that handle being offline handle this too.
    assert issubclass(ServiceOff, OSError)


def test_the_environment_overrides_the_file(path, remote, monkeypatch):
    fake = remote(error=AssertionError("no request expected"))
    monkeypatch.setenv(ENV, "http://localhost:8080")
    assert new_switch().url("geocoder") == "http://localhost:8080/"
    monkeypatch.setenv(ENV, "off")
    with pytest.raises(ServiceOff):
        new_switch().url("geocoder")
    assert fake.calls == 0
