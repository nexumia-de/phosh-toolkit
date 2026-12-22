"""A worker's connections belong to the worker: the main loop never closes
them (nexumia-de/nauta#153). Against a local server, no GTK."""
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from gi.repository import GLib

from phosh_toolkit import http
from phosh_toolkit.testing import run_until


@pytest.fixture
def server():
    """Keeps connections open; `opened` and `closed` hold their ports."""
    opened, closed = [], []

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            opened.append(self.client_address[1])

        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

        def finish(self):
            super().finish()
            closed.append(self.client_address[1])

        def log_message(self, *args):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    httpd.opened, httpd.closed = opened, closed
    httpd.url = f"http://127.0.0.1:{httpd.server_port}/"
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield httpd
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def worker():
    """One thread, kept for the whole test like those of tasks.run()."""
    with ThreadPoolExecutor(max_workers=1) as pool:
        yield lambda fn: pool.submit(fn).result(10)


def run_main_loop(seconds):
    end = GLib.get_monotonic_time() + seconds * 1_000_000
    run_until(lambda: GLib.get_monotonic_time() > end)


def test_an_idle_connection_is_closed_by_its_own_thread(server, worker):
    client = http.Client("test/1.0")

    def get():
        return client.request("GET", server.url).body

    def first():
        client._session().props.idle_timeout = 1       # libsoup's is 60 s
        return get()
    assert worker(first) == b"ok"
    # The time is up while only the main loop runs. Closing the connection
    # there races with the worker's next request.
    run_main_loop(1.5)
    assert server.closed == []
    # The worker drops it itself before it sends again: a connection idle
    # for long may be dead without a sign (NAT).
    assert worker(get) == b"ok"
    assert len(server.opened) == 2
    run_until(lambda: server.closed == server.opened[:1])


def test_a_connection_in_time_is_used_again(server, worker):
    client = http.Client("test/1.0")
    for _ in range(3):
        assert worker(lambda: client.request("GET", server.url).body) == b"ok"
    assert len(server.opened) == 1


def test_a_streamed_answer_is_read_after_open_returned(server, worker):
    client = http.Client("test/1.0")

    def read():
        status, _headers, stream = client.open("GET", server.url)
        data = b""
        while chunk := stream.read_bytes(10).get_data():
            data += chunk
        stream.close(None)
        return status, data
    assert worker(read) == (200, b"ok")
    assert worker(read) == (200, b"ok")
    assert len(server.opened) == 1


def test_a_streamed_answer_can_be_closed_half_way(server, worker):
    client = http.Client("test/1.0")

    def read():
        _status, _headers, stream = client.open("GET", server.url)
        first = stream.read_bytes(1).get_data()
        stream.close(None)
        return first
    assert worker(read) == b"o"
    assert worker(read) == b"o"
