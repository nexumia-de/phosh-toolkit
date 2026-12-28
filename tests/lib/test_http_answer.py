"""What an app gets of an answer from http.Client: repeated headers, and
the headers and body of an answer that becomes an HttpError."""
import io
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from phosh_toolkit import download_fetch, webdav
from phosh_toolkit.http import AUTH, CERTIFICATE_REQUIRED, SERVER, Client, \
    HttpError
from phosh_toolkit.http_headers import Headers

COOKIES = ["session=1; Path=/", "proxy=2; Expires=Wed, 30 Dec 2026 10:00:00 GMT"]
REASON = json.dumps({"detail": "no such option"}).encode()
ANSWERS = {
    "/cookies": (200, [("Set-Cookie", value) for value in COOKIES], b"ok"),
    "/busy": (429, [("Retry-After", "120")], b"slow down"),
    "/down": (503, [("retry-after", "7")], b""),
    "/reason": (422, [("Content-Type", "application/json")], REASON),
    "/signed-out": (401, [("WWW-Authenticate", 'Basic realm="x"')] +
                    [("Set-Cookie", value) for value in COOKIES], b"who?"),
    "/certificate": (400, [("X-Proxy", "nginx")],
                     b"No required SSL certificate was sent"),
}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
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


@pytest.fixture
def url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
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
