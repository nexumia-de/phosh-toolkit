"""Fixtures for the shared package: a small HTTP(S) server that answers
like an app's server, optionally behind mutual TLS."""
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
os.environ["PHOSH_TOOLKIT_TEST_KEYRING"] = "memory"

from gi.repository import Gio  # noqa: E402

from phosh_toolkit import i18n, tasks, testing  # noqa: E402

MEDIA = bytes(range(256)) * 4096   # 1 MiB for range tests


class FakeServer:
    """GET /info answers {"id": server_id}; /media serves MEDIA with
    ranges; /certificate answers {"client": the client certificate's name
    or null}; /private needs "Authorization: Bearer good" (else 401); /nginx
    answers like nginx without a client certificate; /page is a web page;
/redirect?status=302&to=URL redirects to URL; /away redirects to the
    attribute away_to (no query, for the web view); /loop redirects to
    itself.

    With login=True it behaves like a reverse proxy with its own login
    (Pangolin, Authelia, …): without the cookie "proxy-session=ok" a
    browser (Accept: text/html) is redirected to /auth/login, anything else
    gets 401 "Unauthorized". The login page submits itself (as if the user
    signed in); the answer sets the cookie and redirects back.

    With basic="user:password" it behaves like Pangolin's header
    authentication with extended compatibility: a request without that
    HTTP Basic Authorization header gets 401 with WWW-Authenticate; the
    header is passed on to the server unchanged, as Pangolin's Badger
    does."""

    def __init__(self, server_id="server-a", context=None):
        self.server_id = server_id
        self.requests = []
        self.login = False
        self.basic = None
        self.away_to = None
        self.media_rate = 0     # bytes per second for /media; 0 is fast
        self.bodies = []      # of POST, PUT, PATCH and DELETE requests
        owner = self

        class Handler(_Handler):
            server_owner = owner

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.scheme = "http"
        if context is not None:
            self.httpd.socket = context.wrap_socket(self.httpd.socket,
                                                    server_side=True)
            self.scheme = "https"

    @property
    def url(self):
        host, port = self.httpd.server_address
        return f"{self.scheme}://{host}:{port}"

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class _Handler(BaseHTTPRequestHandler):
    server_owner = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _send(self, status, body, content_type="application/json", extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_HEAD(self):
        self.do_GET()

    def _send_slowly(self, status, body, extra, rate):
        """Like a server across a slow link: `rate` bytes per second."""
        import time
        self.send_response(status)
        self.send_header("Content-Type", "audio/flac")
        self.send_header("Content-Length", str(len(body)))
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()
        if self.command == "HEAD":
            return
        step = max(1, rate // 10)
        try:
            for i in range(0, len(body), step):
                self.wfile.write(body[i:i + step])
                time.sleep(0.1)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.server_owner.bodies.append(self.rfile.read(length))
        self.do_GET()

    do_PUT = do_PATCH = do_DELETE = do_POST

    def _proxy_login(self, path):
        """True if the proxy answered instead of the server."""
        basic = self.server_owner.basic
        if basic:
            import base64
            expected = "Basic " + base64.b64encode(basic.encode()).decode()
            if self.headers.get("Authorization") != expected:
                self._send(401, b"Unauthorized", "text/plain",
                           [("WWW-Authenticate", 'Basic realm="pangolin"')])
                return True
        if not self.server_owner.login or \
                "proxy-session=ok" in (self.headers.get("Cookie") or ""):
            return False
        if path == "/auth/login" and self.command == "POST":
            self.send_response(302)
            self.send_header("Set-Cookie", "proxy-session=ok; Path=/; HttpOnly")
            self.send_header("Location", "/info")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/auth/login":
            self._send(200, b"<html><body><form method=post action=/auth/login>"
                       b"<input name=pin value=1234></form>"
                       b"<script>document.forms[0].submit()</script>"
                       b"</body></html>", "text/html")
        elif "text/html" in (self.headers.get("Accept") or ""):
            self.send_response(302)
            self.send_header("Location", "/auth/login")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self._send(401, b"Unauthorized", "text/plain")
        return True

    def do_GET(self):
        owner = self.server_owner
        owner.requests.append((self.command, self.path, dict(self.headers)))
        path = self.path.split("?")[0]
        if self._proxy_login(path):
            return
        if path == "/loop":
            self.send_response(302)
            self.send_header("Location", "/loop")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/away":
            self.send_response(302)
            self.send_header("Location", owner.away_to)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/redirect":
            from urllib.parse import parse_qs, urlsplit
            query = parse_qs(urlsplit(self.path).query)
            self.send_response(int(query.get("status", ["302"])[0]))
            self.send_header("Location", query["to"][0])
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif path == "/info":
            self._send(200, json.dumps({"id": owner.server_id}).encode())
        elif path == "/certificate":
            subject = (self.connection.getpeercert() or {}).get("subject", ())
            names = dict(pair for part in subject for pair in part)
            self._send(200, json.dumps(
                {"client": names.get("commonName")}).encode())
        elif path == "/private":
            ok = self.headers.get("Authorization") == "Bearer good"
            self._send(200 if ok else 401, b"{}")
        elif path == "/page":
            self._send(200, b"<html><body>Sign in</body></html>", "text/html")
        elif path == "/nginx":
            self._send(400, b"<html><head><title>400 No required SSL "
                       b"certificate was sent</title></head></html>",
                       "text/html")
        elif path == "/media":
            start, end = 0, len(MEDIA) - 1
            status, extra = 200, [("Accept-Ranges", "bytes")]
            spec = self.headers.get("Range")
            if spec and spec.startswith("bytes="):
                first, _, last = spec[6:].partition("-")
                start = int(first)
                end = int(last) if last else end
                status = 206
                extra.append(("Content-Range", f"bytes {start}-{end}/{len(MEDIA)}"))
            rate = owner.media_rate
            if rate:
                self._send_slowly(status, MEDIA[start:end + 1], extra, rate)
            else:
                self._send(status, MEDIA[start:end + 1], "audio/flac", extra)
        else:
            self._send(404, b"{}")


@pytest.fixture
def server():
    s = FakeServer().start()
    yield s
    s.stop()


@pytest.fixture(scope="session")
def pki(tmp_path_factory):
    return testing.make_pki(tmp_path_factory.mktemp("pki"))


@pytest.fixture
def mtls_server(pki):
    s = FakeServer(context=testing.server_context(pki)).start()
    yield s
    s.stop()


@pytest.fixture
def trust(pki):
    return Gio.TlsFileDatabase.new(str(pki / "ca.pem"))


@pytest.fixture
def language():
    """i18n.use(); back to English after the test."""
    yield i18n.use
    i18n.use("")


class HeldProbe:
    """Stands in front of an app's probe and holds the check of the proxy
    login page (the client that has cookies) until answer() is called."""

    def __init__(self, monkeypatch):
        self.started, self._go = threading.Event(), threading.Event()
        self._delivered = []
        run = tasks.run

        def watched(fn, done=None, *args):
            def deliver(result, error):
                if done is not None:
                    done(result, error)
                if self._go.is_set():
                    self._delivered.append(error)
            return run(fn, deliver, *args)
        monkeypatch.setattr(tasks, "run", watched)

    def wrap(self, probe):
        def held(http, url, timeout):
            if http.cookies:
                self.started.set()
                self._go.wait(20)
            return probe(http, url, timeout)
        return held

    def answer(self):
        """Let the server answer; returns once the answer was handled."""
        self._go.set()
        testing.run_until(lambda: self._delivered)
        assert self._delivered[0] is None       # it was a success

    def release(self):
        self._go.set()


@pytest.fixture
def held_probe(monkeypatch):
    held = HeldProbe(monkeypatch)
    yield held
    held.release()


@pytest.fixture
def prompting_keyring():
    """See prompting_keyring.py. Needs a display."""
    import gi
    gi.require_version("Adw", "1")
    from gi.repository import Adw

    from prompting_keyring import PromptingKeyring
    Adw.init()
    keyring = PromptingKeyring()
    yield keyring
    keyring.answered.set()
    keyring.forget_memory()
