"""HTTP with libsoup 3 from worker threads, with an optional client
certificate. Every thread gets its own SoupSession, so connections are
reused within a thread and no session is shared between threads; the
main loop has no part in them either (see Client._session).
No GTK."""
import base64
import threading
from urllib.parse import urlsplit

import gi

gi.require_version("Soup", "3.0")
from gi.repository import Gio, GLib, Soup  # noqa: E402

from phosh_toolkit import redirects  # noqa: E402
from phosh_toolkit.http_headers import Headers  # noqa: E402
# origin() is part of this module's interface.
from phosh_toolkit.redirects import origin  # noqa: E402,F401

NETWORK = "network"          # no route, DNS, refused, timeout
TLS = "tls"                  # handshake failed, untrusted server
CERTIFICATE_REQUIRED = "certificate-required"
AUTH = "auth"                # 401
CANCELLED = "cancelled"      # the caller's Gio.Cancellable was cancelled
SERVER = "server"            # other HTTP errors
# A reverse proxy in front of the server wants its own login (SSO);
# HttpError.url is the address to open in the login window.
PROXY_LOGIN = "proxy-login"

# The most bytes of an answer request() holds in memory; far above any
# answer of the apps' servers, far below what a phone has.
MAX_BODY = 64 * 1024 * 1024
_CHUNK = 64 * 1024


class HttpError(Exception):
    """`challenge` is the WWW-Authenticate header of a 401, e.g.
    'Basic realm="pangolin"': a proxy that wants HTTP Basic auth.

    `headers` (http_headers.Headers) and `body` (bytes) are those of the
    answer with `status`, e.g. for the Retry-After of a 429 or the JSON
    reason of a 422; empty without a `status`. They are not part of the
    message and may hold personal data or cookies: never log them."""

    def __init__(self, kind, message, status=0, url="", challenge="",
                 headers=None, body=b""):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.url = url
        self.challenge = challenge
        self.headers = headers if isinstance(headers, Headers) else \
            Headers((headers or {}).items())
        self.body = body

    @property
    def wants_basic(self):
        return self.challenge.lower().startswith("basic")


def page_url(url):
    """`url` without user info, query and fragment: what may be shown or
    opened in a login window. A query can carry credentials or tokens,
    and the proxy passes the address on to its identity provider."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{parts.path}"


def _shown(url):
    """page_url(url) for messages and log lines, also for an address
    urlsplit rejects."""
    try:
        return page_url(url)
    except ValueError:
        return url.split("?")[0].split("#")[0].rpartition("@")[2]


def proxy_login(url, challenge=""):
    url = page_url(url)
    if challenge.lower().startswith("basic"):
        return HttpError(PROXY_LOGIN, "The proxy in front of the server asks "
                         "for its user name and password", url=url,
                         challenge=challenge)
    return HttpError(PROXY_LOGIN, "The proxy in front of the server asks for "
                     "its own login", url=url, challenge=challenge)


def basic_auth(user, password):
    """The Authorization header value of HTTP Basic auth."""
    pair = f"{user}:{password}".encode("utf-8")
    return "Basic " + base64.b64encode(pair).decode("ascii")


def classify(error):
    """HttpError for a GLib.Error from libsoup or GIO."""
    text = (error.message or "").lower()
    # With TLS 1.3 the server rejects a missing certificate after the
    # handshake, which GnuTLS reports as a received alert, not as
    # CERTIFICATE_REQUIRED.
    if error.matches(Gio.tls_error_quark(), Gio.TlsError.CERTIFICATE_REQUIRED) \
            or "certificate is required" in text:
        return HttpError(CERTIFICATE_REQUIRED,
                         "The server asks for a client certificate")
    if error.domain == GLib.quark_to_string(Gio.tls_error_quark()):
        return HttpError(TLS, f"Secure connection failed: {error.message}")
    # GnuTLS reports a rejected client certificate as a generic alert.
    if "certificate" in text or "tls" in text or "handshake" in text:
        return HttpError(TLS, f"Secure connection failed: {error.message}")
    return HttpError(NETWORK, error.message or "Network error")


def is_certificate_page(body):
    """nginx answers a missing client certificate with HTTP 400 "No
    required SSL certificate was sent" (TLS 1.3 completes the handshake
    first); other proxies use similar pages."""
    text = (body or b"")[:2000].lower()
    return b"ssl certificate" in text or b"client certificate" in text


class Response:
    """`headers` is an http_headers.Headers, `body` bytes."""

    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body


class Client:
    """`user_agent` is sent with every request, e.g.
    "MyApp/1.0 (+https://github.com/owner/myapp)"."""

    def __init__(self, user_agent):
        self.user_agent = user_agent
        self._local = threading.local()
        # Read by every thread, replaced by the main thread.
        self.certificate = None
        # Lower-case host names that get the certificate besides the host
        # a request is made to: the hosts a redirect may lead to that
        # sit behind the same mutual TLS (the other address of the
        # server, an identity provider). Replaced as a whole.
        self.certificate_hosts = frozenset()
        # Trusted CAs for the server certificate; None is the system's.
        # Tests set their own CA here.
        self.tls_database = None
        # Cookie header per origin (see origin()): the session of a
        # reverse proxy's own login (proxy_login.py). Replaced as a whole.
        self.cookies = {}
        # Authorization header per origin: HTTP Basic auth that a reverse
        # proxy asks for (Pangolin's header authentication,
        # proxy_login.ProxyCredentials). An Authorization header the app
        # sets itself wins. Replaced as a whole.
        self.proxy_auth = {}

    def _session(self):
        """This thread's session, with the connections closed that were
        idle for too long.

        libsoup closes those (after 60 s) from a timer in the main
        context that is the thread's default when the session is made. In
        a worker that would be the application's: the main loop then
        closed connections the worker was using or freeing, which crashed
        (nexumia-de/nauta#153). So the session is made with a context of
        its own, which only runs here, before each request. It is not the
        default during the requests: libsoup aborts when a stream from
        open() is closed under another default than it was opened.

        libsoup reuses an open connection whatever certificate it was
        made with, so another `certificate` means a new session. The old
        one goes when its last stream is closed. The request then uses
        `_local.certificate` for every hop: `certificate` may change
        meanwhile, and a connection made with the new one would stay in
        the session of the old one."""
        certificate = self.certificate
        session = getattr(self._local, "session", None)
        if session is None or \
                not _same_certificate(certificate, self._local.certificate):
            context = getattr(self._local, "context", None)
            if context is None:
                context = self._local.context = GLib.MainContext.new()
            context.push_thread_default()
            try:
                session = Soup.Session(user_agent=self.user_agent, timeout=30,
                                       max_conns_per_host=4)
            finally:
                context.pop_thread_default()
            if self.tls_database is not None:
                session.set_tls_database(self.tls_database)
            self._local.session = session
            self._local.certificate = certificate
        while self._local.context.iteration(False):
            pass
        return session

    def _certificate_for(self, host, asked):
        """The certificate for a hop to `host` of a request the app made
        to the host `asked`, or None: a redirect never chooses who the
        app identifies itself to."""
        certificate = self._local.certificate
        if certificate is None or \
                host.lower() not in {asked, *self.certificate_hosts}:
            return None
        return certificate

    def _withheld(self, host, first_url):
        """A hop to `host` got no certificate although there is one."""
        return self._local.certificate is not None and self._certificate_for(
            host, redirects.host(first_url)) is None

    def _message(self, method, url, headers, body, content_type, asked,
                 length=None, progress=None):
        try:
            msg = Soup.Message.new(method, url)
        except TypeError:
            msg = None
        if msg is None:
            raise HttpError(NETWORK, f"Invalid address {_shown(url)}")
        # Redirects are followed by _send(), so that the headers below
        # are set again for each hop's own origin.
        msg.add_flags(Soup.MessageFlags.NO_REDIRECT)
        for name, value in (headers or {}).items():
            msg.props.request_headers.replace(name, value)
        if isinstance(body, Gio.InputStream):
            # Streamed from a file (the upload engine): never held in
            # memory as a whole; libsoup sends Content-Length `length`.
            msg.set_request_body(content_type, body, length)
            if progress is not None:
                msg.connect("wrote-body-data",
                            lambda _msg, size: progress(size))
        elif body is not None:
            msg.set_request_body_from_bytes(content_type,
                                            GLib.Bytes.new(body))
        # Without a certificate the handshake fails with
        # CERTIFICATE_REQUIRED when the server asks for one, which the
        # connection form turns into "choose your client certificate".
        certificate = self._certificate_for(redirects.host(url), asked)
        if certificate is not None:
            msg.set_tls_client_certificate(certificate)
        msg.connect("network-event", _before_handshake, certificate)
        key = origin(url)
        cookie = self.cookies.get(key)
        if cookie:
            msg.props.request_headers.replace("Cookie", cookie)
        auth = self.proxy_auth.get(key)
        if auth and not _header(headers or {}, "Authorization"):
            msg.props.request_headers.replace("Authorization", auth)
        return msg

    def request(self, method, url, headers=None, body=None,
                content_type="application/json", timeout=None, *,
                length=None, progress=None, cancellable=None,
                max_body=MAX_BODY):
        """Blocking request in the calling (worker) thread.

        `body` is bytes, or a Gio.InputStream of `length` bytes (an
        upload); `progress(n)` is then called in this thread for every
        `n` bytes of it written. Redirects of such a request are never
        followed (see redirects.next_hop), so the stream is read once.
        Cancelling `cancellable` ends the request at once with HttpError
        `CANCELLED`, also half way through the body.

        An answer longer than `max_body` bytes (after decompression) is
        an HttpError `SERVER` with the answer's status, e.g. 200, and no
        body; of a longer error page only the start is kept. Files go
        through open()."""
        session = self._session()
        if timeout is not None:
            session.props.timeout = timeout
        try:
            # One byte more than allowed tells a longer answer.
            msg, data = self._send(session, method, url, headers, body,
                                   content_type, read=max_body + 1,
                                   cancellable=cancellable, length=length,
                                   progress=progress)
        finally:
            if timeout is not None:
                session.props.timeout = 30
        status = int(msg.get_status())  # a Soup.Status prints as an enum
        response = Response(status, _headers(msg.props.response_headers),
                            data[:max_body])
        if _wants_json(headers) and status < 400 and \
                _header(response.headers, "Content-Type").startswith("text/html"):
            # An API never answers with a web page: a proxy's login page,
            # usually reached through a redirect.
            raise proxy_login(url)
        if status in (400, 403) and is_certificate_page(response.body):
            if self._withheld(msg.get_uri().get_host() or "", url):
                raise proxy_login(url)
            raise HttpError(CERTIFICATE_REQUIRED,
                            "The server asks for a client certificate", status,
                            headers=response.headers, body=response.body)
        if status == 401:
            raise HttpError(AUTH, "Signed out by the server", status,
                            challenge=_header(response.headers, "WWW-Authenticate"),
                            headers=response.headers, body=response.body)
        if status >= 400:
            raise HttpError(SERVER, f"Server error {status}", status,
                            headers=response.headers, body=response.body)
        if len(data) > max_body:
            raise HttpError(SERVER, "The server's answer is too large",
                            status, headers=response.headers)
        return response

    def open(self, method, url, headers=None, body=None,
             content_type="application/x-www-form-urlencoded",
             cancellable=None):
        """Blocking request that returns (status, headers, input stream)
        before the body is read, for the media proxy and the download
        engine; the headers are an http_headers.Headers. Cancelling `cancellable` (a Gio.Cancellable, from any
        thread) ends the wait for the headers at once with HttpError
        `CANCELLED`."""
        msg, stream = self._send(self._session(), method, url, headers,
                                 body, content_type,
                                 cancellable=cancellable)
        return int(msg.get_status()), \
            _headers(msg.props.response_headers), stream

    def _send(self, session, method, url, headers, body, content_type,
              read=None, cancellable=None, length=None, progress=None):
        """(message, input stream) of the last hop, following redirects
        (see redirects.py); with `read` the first `read` bytes of the
        body instead of the stream."""
        first = url
        asked = redirects.host(url)
        for _ in range(redirects.MAX_HOPS + 1):
            msg = self._message(method, url, headers, body, content_type,
                                asked, length, progress)
            try:
                result = session.send(msg, cancellable)
                if read is not None:
                    result = _read(result, read, cancellable)
            except GLib.Error as e:
                if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
                    raise HttpError(CANCELLED, "Cancelled") from None
                error = classify(e)
                if error.kind == CERTIFICATE_REQUIRED and \
                        self._withheld(redirects.host(url), first):
                    # Another host asks for the certificate: a login in
                    # front of the server, which the login window shows
                    # (it knows the hosts that may get the certificate).
                    error = proxy_login(first)
                raise error from None
            location = msg.props.response_headers.get_one("Location")
            hop = redirects.next_hop(method, url, msg.get_status(),
                                     location)
            if hop is None or isinstance(body, Gio.InputStream):
                return msg, result
            if read is None:
                result.close(None)
            next_method, next_url = hop
            if redirects.is_downgrade(url, next_url):
                raise HttpError(TLS, "The server redirects to an address "
                                "without encryption")
            headers = redirects.carried_headers(headers, url, next_url)
            method, url, body = next_method, next_url, None
        raise HttpError(NETWORK, "Too many redirects")


def _read(stream, limit, cancellable):
    """The first `limit` bytes of a body; closes the stream."""
    parts = []
    try:
        while limit > 0:
            part = stream.read_bytes(min(limit, _CHUNK),
                                     cancellable).get_data()
            if not part:
                break
            parts.append(part)
            limit -= len(part)
    finally:
        try:
            stream.close(None)
        except GLib.Error:
            pass    # what was read, or the error of reading it, counts
    return b"".join(parts)


def _before_handshake(_msg, event, connection, certificate):
    """Give a new TLS connection its client certificate, or None, before
    the server can ask for it.

    Otherwise GnuTLS's handshake thread asks libsoup through a
    Gio.TlsInteraction, which answers on the application's main context:
    the request waits for the main loop, and while no main loop runs, that
    thread runs the app's timers and redraws itself, which crashes or
    hangs GTK (nexumia-de/vestigia#94).

    Its session is not kept for later connections: glib-networking looks
    those up without regard to a certificate set this late, and the
    server then takes the client for who it was in the old session
    (issue #210). For connections without a certificate too, or one
    chosen after a refused request would not count."""
    if event == Gio.SocketClientEvent.TLS_HANDSHAKING:
        if certificate is not None:
            connection.set_certificate(certificate)
        connection.set_interaction(None)
        connection.set_property("session-resumption-enabled", False)


def _same_certificate(one, other):
    """Also for a file that was loaded again. With the chain, which is
    sent too and which is_same() leaves out."""
    if one is None or other is None:
        return one is other
    return one.is_same(other) and \
        _same_certificate(one.get_issuer(), other.get_issuer())


def _wants_json(headers):
    return "json" in (_header(headers or {}, "Accept") or "")


def _header(headers, name):
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return ""


def _headers(soup_headers):
    pairs = []
    soup_headers.foreach(lambda name, value: pairs.append((name, value)))
    return Headers(pairs)
