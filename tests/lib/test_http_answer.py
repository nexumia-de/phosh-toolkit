"""What an app gets of an answer from http.Client: repeated headers, and
the headers and body of an answer that becomes an HttpError."""
import gzip
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from phosh_toolkit import download_fetch, webdav
from phosh_toolkit.http import AUTH, CERTIFICATE_REQUIRED, SERVER, Client, \
    HttpError
from phosh_toolkit.http_headers import Headers, retry_after

COOKIES = ["session=1; Path=/", "proxy=2; Expires=Wed, 30 Dec 2026 10:00:00 GMT"]
REASON = json.dumps({"detail": "no such option"}).encode()
ANSWERS = {
    "/cookies": (200, [("Set-Cookie", value) for value in COOKIES], b"ok"),
    "/busy": (429, [("Retry-After", "120")], b"slow down"),
    "/down": (503, [("retry-after", "7")], b""),
    "/reason": (422, [("Content-Type", "application/json")], REASON),
    "/signed-out": (401, [("WWW-Authenticate", 'Basic realm="x"')] +
                    [("Set-Cookie", value) for value in COOKIES], b"who?"),
    "/big": (200, [("X-Big", "yes")], b"x" * 300_000),
    "/big-error": (500, [], b"x" * 300_000),
    "/big-signed-out": (401, [], b"x" * 300_000),
    "/big-gzip": (200, [("Content-Encoding", "gzip")],
                  gzip.compress(b"x" * 300_000)),
    "/certificate": (400, [("X-Proxy", "nginx")],
                     b"No required SSL certificate was sent"),
}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path == "/endless":
            self.send_response(200)
            self.end_headers()      # no length: until the client has enough
            try:
                while True:
                    self.wfile.write(b"x" * 65536)
            except OSError:
                self.server.hung_up.set()
                self.close_connection = True
            return
        status, headers, body = ANSWERS[self.path]
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_PROPFIND = do_GET

    def log_message(self, *_args):
        pass


class Url(str):
    def __new__(cls, text, server):
        url = super().__new__(cls, text)
        url.server = server
        return url


@pytest.fixture
def url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    server.hung_up = threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield Url(f"http://127.0.0.1:{server.server_port}", server)
    server.shutdown()
    server.server_close()


def refused(url, path):
    with pytest.raises(HttpError) as e:
        Client("Test/1.0").request("GET", url + path)
    return e.value


def test_request_keeps_repeated_headers(url):
    headers = Client("Test/1.0").request("GET", url + "/cookies").headers
    assert headers.get_all("set-cookie") == COOKIES
    # As before for code that reads it as a dict.
    assert headers["Set-Cookie"] == COOKIES[-1]
    assert dict(headers)["Content-Length"] == "2"


def test_open_keeps_repeated_headers(url):
    _status, headers, stream = Client("Test/1.0").open("GET", url + "/cookies")
    stream.close(None)
    assert headers.get_all("Set-Cookie") == COOKIES


@pytest.mark.parametrize("path, status, pause", [("/busy", 429, "120"),
                                                 ("/down", 503, "7")])
def test_error_has_retry_after(url, path, status, pause):
    error = refused(url, path)
    assert (error.kind, error.status) == (SERVER, status)
    assert error.headers.get_one("Retry-After") == pause


def test_error_has_the_body_but_does_not_show_it(url):
    error = refused(url, "/reason")
    assert json.loads(error.body) == {"detail": "no such option"}
    assert str(error) == "Server error 422"
    assert "option" not in repr(error)


def test_signed_out_and_certificate_errors_have_the_answer(url):
    error = refused(url, "/signed-out")
    assert error.kind == AUTH and error.wants_basic
    assert error.headers.get_all("Set-Cookie") == COOKIES
    assert error.body == b"who?"
    error = refused(url, "/certificate")
    assert error.kind == CERTIFICATE_REQUIRED
    assert error.headers.get_one("X-Proxy") == "nginx"
    assert b"SSL certificate" in error.body


def test_error_without_an_answer_is_empty(url):
    error = HttpError(SERVER, "No answer")
    assert error.headers.get_all("Retry-After") == [] and error.body == b""
    assert HttpError(SERVER, "x", 503, headers={"retry-after": "3"}) \
        .headers.get_one("Retry-After") == "3"


def test_webdav_error_has_the_answer(url):
    def send(method, path, headers, body=None, **kwargs):
        return Client("Test/1.0").request(method, url + path, headers, body,
                                          **kwargs)
    with pytest.raises(HttpError) as e:
        webdav.stat(send, "/cookies")
    assert e.value.headers.get_all("Set-Cookie") == COOKIES
    assert e.value.body == b"ok"


def test_download_error_has_the_headers():
    with pytest.raises(HttpError) as e:
        download_fetch._answer(503, Headers([("retry-after", "7")]),
                               io.BytesIO(), 0)
    assert e.value.headers.get_one("Retry-After") == "7"


def test_headers_ignore_case_and_keep_the_order():
    headers = Headers([("Via", "a"), ("via", "b"), ("Via", "c")])
    assert headers.get_all("VIA") == ["a", "b", "c"]
    assert headers.get_one("vIa") == "c"
    assert headers == {"Via": "c", "via": "b"}
    assert headers.get_one("Age") == "" and headers.get_one("Age", None) is None


@pytest.mark.parametrize("path", ["/big", "/big-gzip"])
def test_an_answer_over_the_limit_is_refused(url, path):
    client = Client("Test/1.0")
    assert client.request("GET", url + path, max_body=300_000).body == \
        b"x" * 300_000
    with pytest.raises(HttpError) as e:
        client.request("GET", url + path, max_body=299_999)
    assert (e.value.kind, e.value.status, e.value.body) == (SERVER, 200, b"")
    # The thread's session goes on working.
    assert client.request("GET", url + "/cookies").body == b"ok"


def test_an_endless_answer_ends_at_the_limit(url):
    with pytest.raises(HttpError) as e:
        Client("Test/1.0").request("GET", url + "/endless", max_body=10 ** 6)
    assert "too large" in str(e.value)
    assert url.server.hung_up.wait(5)


def test_a_long_error_page_is_cut_and_stays_its_error(url):
    for path, kind in (("/big-error", SERVER), ("/big-signed-out", AUTH)):
        with pytest.raises(HttpError) as e:
            Client("Test/1.0").request("GET", url + path, max_body=1000)
        assert (e.value.kind, e.value.body) == (kind, b"x" * 1000)


NOW = 1798797600.0      # Fri, 01 Jan 2027 10:00:00 GMT


@pytest.mark.parametrize("value, pause", [
    ("120", 120), (" 7 ", 7), ("0", 0), ("9" * 400, float("inf")),
    ("Fri, 01 Jan 2027 10:02:00 GMT", 120),
    ("Fri, 01 Jan 2027 10:02:00 -0000", 120),
    ("Fri, 01 Jan 2027 09:00:00 GMT", 0),
    ("", 0), ("-5", 0), ("1.5", 0), ("soon", 0), ("\u0663", 0),
    ("Fri, 99 Jan 2027 10:00:00 GMT", 0)])
def test_retry_after(value, pause):
    assert retry_after(Headers([("retry-after", value)]), NOW) == pause


def test_no_retry_after():
    assert retry_after(Headers(), NOW) == 0
