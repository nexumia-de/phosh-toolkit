"""The media proxy's tee hook: a completely streamed answer reaches the
sink byte for byte; everything else ends in abort(); no hook, no change."""
import threading
import urllib.request

import pytest

from download_server import DownloadServer
from phosh_toolkit.http import Client
from phosh_toolkit.proxy import MediaProxy

DATA = bytes(range(256)) * 1024     # 256 KiB, more than one chunk


class Sink:
    def __init__(self, fail_write=False):
        self.data, self.events, self.fail_write = b"", [], fail_write
        self.ended = threading.Event()

    def write(self, data):
        if self.fail_write:
            raise OSError("disk full")
        self.data += data

    def finish(self):
        self.events.append("finish")
        self.ended.set()

    def abort(self):
        self.events.append("abort")
        self.ended.set()


@pytest.fixture
def origin():
    s = DownloadServer({"/song": DATA}).start()
    yield s
    s.stop()


@pytest.fixture
def make(origin):
    proxies, sinks, asked = [], [], []

    def make(**kwargs):
        def tee(path, status, headers):
            asked.append((path, status, headers))
            sink = Sink(**kwargs)
            sinks.append(sink)
            return sink
        http = Client("Test/1.0")
        proxy = MediaProxy(lambda path: (http, origin.url + path, {}), tee=tee)
        proxies.append(proxy)
        return proxy, sinks, asked
    yield make
    for proxy in proxies:
        proxy.stop()


def get(proxy, range_=None):
    headers = {"Range": range_} if range_ else {}
    request = urllib.request.Request(proxy.url("/song?id=1"), headers=headers)
    with urllib.request.urlopen(request, timeout=10) as response:
        return response.status, response.read()


def test_complete_answer_is_handed_over(make):
    proxy, sinks, asked = make()
    assert get(proxy) == (200, DATA)
    assert sinks[0].ended.wait(5)
    assert sinks[0].data == DATA and sinks[0].events == ["finish"]
    path, status, headers = asked[0]
    assert path == "/song?id=1" and proxy.secret not in path
    assert status == 200 and headers["Content-Length"] == str(len(DATA))


def test_range_from_zero_to_the_end_counts(make):
    proxy, sinks, _ = make()
    assert get(proxy, "bytes=0-")[0] == 206
    assert sinks[0].ended.wait(5)
    assert sinks[0].data == DATA and sinks[0].events == ["finish"]


def test_range_from_the_middle_is_not_offered(make):
    proxy, sinks, asked = make()
    assert get(proxy, "bytes=1000-") == (206, DATA[1000:])
    assert asked == [] and sinks == []


def test_short_body_aborts(make, origin):
    proxy, sinks, _ = make()
    origin.break_after = [1000]
    with pytest.raises(Exception):
        get(proxy)
    assert sinks[0].ended.wait(5)
    assert sinks[0].events == ["abort"] and len(sinks[0].data) == 1000


def test_player_leaving_aborts(make, origin):
    proxy, sinks, _ = make()
    origin.rate = 40_000
    request = urllib.request.Request(proxy.url("/song"))
    response = urllib.request.urlopen(request, timeout=10)
    response.read(10)
    response.close()
    assert sinks[0].ended.wait(10)
    assert sinks[0].events == ["abort"]


def test_reroute_aborts(make, origin):
    proxy, sinks, _ = make()
    origin.rate = 40_000
    response = urllib.request.urlopen(proxy.url("/song"), timeout=10)
    response.read(10)
    proxy.reroute()
    assert sinks[0].ended.wait(10)
    assert sinks[0].events == ["abort"]
    response.close()


def test_unwanted_answer_is_just_forwarded(origin):
    http = Client("Test/1.0")
    proxy = MediaProxy(lambda path: (http, origin.url + path, {}),
                       tee=lambda path, status, headers: None)
    try:
        assert get(proxy) == (200, DATA)
    finally:
        proxy.stop()


def test_failing_sink_never_stops_playback(make):
    proxy, sinks, _ = make(fail_write=True)
    assert get(proxy) == (200, DATA)
    assert sinks[0].ended.wait(5) and sinks[0].events == ["abort"]


def test_unknown_length_is_not_offered(make, origin):
    proxy, sinks, asked = make()
    origin.chunked = True
    assert get(proxy) == (200, DATA)
    assert asked == []


def test_no_tee_by_default(origin):
    http = Client("Test/1.0")
    proxy = MediaProxy(lambda path: (http, origin.url + path, {}))
    try:
        assert proxy.tee is None and get(proxy) == (200, DATA)
    finally:
        proxy.stop()
