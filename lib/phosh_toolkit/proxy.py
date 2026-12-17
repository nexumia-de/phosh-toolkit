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
import weakref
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


# Proxies that are serving; Media finds its proxy here (find()).
_LIVE = weakref.WeakSet()


def find(uri):
    """The serving MediaProxy whose URLs `uri` is one of, or None."""
    for proxy in list(_LIVE):
        if proxy.owns(uri):
            return proxy
    return None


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
        self._active = {}      # Gio.Cancellable -> path, of running requests
        self._router_url = None
        self._following = None
        router = router or getattr(forward, "__self__", None)
        if isinstance(router, Router):
            self.follow(router)

    def reroute(self):
        """Cut the running upstream reads, e.g. after the route changed:
        the player's HTTP source reconnects (with a Range from where it
        was), and forward() then gives the new address."""
        self._cut()

    def _cut(self, prefix=None):
        with self._lock:
            active = [c for c, path in self._active.items()
                      if prefix is None or path.startswith(prefix)]
        for cancellable in active:
            cancellable.cancel()
        return active

    def end_streams(self, prefix=None, timeout=0.5):
        """Cut the running requests, also those still waiting for the
        server's headers, close the player's connections, and wait (at
        most `timeout` s) until the handlers are done. `prefix`: only the
        requests whose server path (without the secret) starts with it,
        so one player's stop leaves the others playing; None: all.
        `Media.stop()` calls it first: a player that stops with a request
        in flight crashes libsoup (nexumia-de/nauta#108)."""
        cut = self._cut(prefix)
        with self._idle:
            self._idle.wait_for(
                lambda: not any(c in self._active for c in cut), timeout)

    def owns(self, uri):
        """Whether `uri` is one of this proxy's URLs."""
        server = self._server
        return bool(server) and uri.startswith(
            f"http://127.0.0.1:{server.server_address[1]}/{self.secret}/")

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
        _LIVE.add(self)
        threading.Thread(target=self._server.serve_forever, daemon=True,
                         name="media-proxy").start()

    def stop(self):
        _LIVE.discard(self)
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
        # Registered before the server is asked, so end_streams() also
        # cuts a request that still waits for the headers.
        cancellable = Gio.Cancellable()
        with self.owner._lock:
            self.owner._active[cancellable] = self.path[len(prefix) - 1:]
        try:
            self._serve(method, prefix, cancellable)
        finally:
            with self.owner._idle:
                self.owner._active.pop(cancellable, None)
                self.owner._idle.notify_all()

    def _serve(self, method, prefix, cancellable):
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
                status, upstream, stream = client.open("POST", url, headers, body[0],
                                                    cancellable=cancellable)
            else:
                status, upstream, stream = client.open(method, url, headers,
                                                    cancellable=cancellable)
        except HttpError as e:
            text = redact(str(e), self.owner.secret)
            log.info("proxy: %s", text)
            if cancellable.is_cancelled():   # reroute() or end_streams()
                self.close_connection = True
                return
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
            try:
                stream.close(None)
            except GLib.Error:
                pass


def _get(headers, name):
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None
