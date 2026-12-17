"""Local HTTP proxy between GStreamer and the server
(phosh-toolkit docs/shared-connection.md).

GStreamer's HTTP sources and its HLS downloader can't present a client
certificate, and access tokens should not sit in the URLs the player
sees. The player therefore opens http://127.0.0.1:<port>/<secret>/<path>;
this proxy asks the app where that path lives (current server address,
credentials as header or query) and forwards the request with the client
certificate, streaming the answer back. Range requests pass through, so
seeking works. No GTK."""
import hmac
import logging
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from gi.repository import Gio, GLib

from phosh_toolkit.http import HttpError
from phosh_toolkit.redact import redact  # noqa: F401 (also for apps)
from phosh_toolkit.proxy_tee import Tee
from phosh_toolkit.router import Router

log = logging.getLogger("phosh_toolkit.proxy")

CHUNK = 64 * 1024
FORWARD_REQUEST = ("Range", "If-Range", "Accept")
FORWARD_RESPONSE = ("Content-Type", "Content-Length", "Content-Range",
                    "Accept-Ranges", "Last-Modified", "ETag")


class MediaProxy:
    """`forward(path)` returns (http.Client, upstream URL, headers) for a
    path like "/Videos/<id>/stream?…"; it is called in the proxy's
    threads for every request. It may return a fourth item, a form body
    (bytes): the request then goes up as POST with that body, so
    credentials can travel in the body instead of the URL (Subsonic's
    formPost); the answer to a HEAD is still sent without body.

    When `forward` is a method of a router.Router (the usual
    `MediaProxy(connection.forward)`), the proxy follows that router by
    itself (follow()): a playing stream moves to the new address when the
    route changes. `router` names it explicitly otherwise.

    `tee(path, status, headers)` (optional, off by default) is asked for
    each answer to a whole file (a 200 with Content-Length, or a 206 from
    0 to the end) and returns a sink or None. `path` is the server path
    without the proxy secret, `headers` the response headers passed on.
    The sink gets every forwarded chunk as `write(bytes)`, then
    `finish()` when the whole body reached the player, else `abort()`
    (seek, stop, reroute, short body). Sink errors never stop playback."""

    def __init__(self, forward, router=None, tee=None):
        self.forward = forward
        self.tee = tee
        self.secret = secrets.token_urlsafe(24)
        self._server = None
        self._lock = threading.Lock()
        self._idle = threading.Condition(self._lock)
        self._active = set()     # Gio.Cancellable of running upstream reads
        self._router_url = None
        self._following = None
        router = router or getattr(forward, "__self__", None)
        if isinstance(router, Router):
            self.follow(router)

    def reroute(self):
        """Cut the running upstream reads, e.g. after the route changed:
        the player's HTTP source reconnects (with a Range from where it
        was), and forward() then gives the new address."""
        with self._lock:
            active = list(self._active)
        for cancellable in active:
            cancellable.cancel()

    def end_streams(self, timeout=0.5):
        """Cut the running upstream reads and close the player's
        connections, and wait (at most `timeout` s) until the handlers
        are done. `Media.stop()` calls it first: a player that stops with
        a request in flight crashes libsoup (nexumia-de/nauta#108)."""
        self.reroute()
        with self._idle:
            self._idle.wait_for(lambda: not self._active, timeout)

    def follow(self, router):
        """reroute() whenever `router` (router.Router) switches to another
        address, so playback moves from the local to the remote address
        (and back) without waiting for a timeout. Called by the constructor
        for a router's forward(); calling it again does nothing."""
        if self._following is router:
            return
        self._following = router
        self._router_url = router.base_url

        def changed(r):
            if r.base_url and r.base_url != self._router_url:
                if self._router_url:
                    log.info("proxy: route changed, reconnecting streams")
                    self.reroute()
                self._router_url = r.base_url
        router.connect("state-changed", changed)

    def start(self):
        if self._server:
            return
        proxy = self

        class Handler(_Handler):
            owner = proxy

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        threading.Thread(target=self._server.serve_forever, daemon=True,
                         name="media-proxy").start()

    def stop(self):
        if self._server:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def url(self, path):
        """Local URL for a server path; the path must start with "/"."""
        self.start()
        port = self._server.server_address[1]
        return f"http://127.0.0.1:{port}/{self.secret}{path}"


class _Handler(BaseHTTPRequestHandler):
    owner = None
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        # The request line holds the secret, the only guard of this
        # loopback relay, and a query may hold credentials.
        log.debug(fmt, *(redact(a, self.owner.secret) for a in args))

    def _bad_gateway(self, text):
        # As the body: the status line takes Latin-1 only.
        self.send_error(502, explain=text)

    def handle(self):
        try:
            super().handle()
        except ConnectionError:
            pass    # the player left between two requests

    def do_HEAD(self):
        self._forward("HEAD")

    def do_GET(self):
        self._forward("GET")

    def _forward(self, method):
        prefix = f"/{self.owner.secret}/"
        # compare_digest: the time taken tells nothing about the secret.
        if not hmac.compare_digest(self.path[:len(prefix)].encode(),
                                   prefix.encode()):
            self.send_error(404)
            return
        try:
            client, url, extra, *body = self.owner.forward(self.path[len(prefix) - 1:])
        except Exception as e:  # not signed in, no route
            text = redact(str(e), self.owner.secret)
            log.info("proxy: %s", text)
            self._bad_gateway(text)
            return
        # identity: libsoup would decode a compressed body, which would
        # then no longer match the Content-Length passed on.
        headers = dict(extra or {}, **{"Accept-Encoding": "identity"})
        for name in FORWARD_REQUEST:
            if self.headers.get(name):
                headers[name] = self.headers[name]
        try:
            if body and body[0] is not None:
                status, upstream, stream = client.open("POST", url, headers, body[0])
            else:
                status, upstream, stream = client.open(method, url, headers)
        except HttpError as e:
            text = redact(str(e), self.owner.secret)
            log.info("proxy: %s", text)
            self._bad_gateway(text)
            return
        self.send_response(status)
        length_known = False
        for name in FORWARD_RESPONSE:
            value = _get(upstream, name)
            if value is not None:
                self.send_header(name, value)
                length_known |= name == "Content-Length"
        if not length_known:
            # Unknown length (live transcode): end the body by closing.
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if method == "HEAD":
            stream.close(None)
            return
        sent = {name: value for name in FORWARD_RESPONSE
                if (value := _get(upstream, name)) is not None}
        tee = Tee.open(self.owner.tee, self.path[len(prefix) - 1:], status, sent)
        done = False
        cancellable = Gio.Cancellable()
        with self.owner._lock:
            self.owner._active.add(cancellable)
        try:
            while True:
                data = stream.read_bytes(CHUNK, cancellable).get_data()
                if not data:
                    done = True
                    break
                self.wfile.write(data)
                if tee:
                    tee.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # the player seeked or stopped
        except GLib.Error as e:
            # Also reroute(): closing makes the player reconnect.
            log.info("proxy: upstream: %s", e.message)
            self.close_connection = True
            try:    # the player sees the end now, not after the handler
                self.connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        finally:
            if tee:
                tee.end(done)
            with self.owner._idle:
                self.owner._active.discard(cancellable)
                self.owner._idle.notify_all()
            try:
                stream.close(None)
            except GLib.Error:
                pass


def _get(headers, name):
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None
