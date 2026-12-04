"""A file server for the download tests that can misbehave on request:
break a connection half way, ignore ranges, change a file, answer with
an error first, send a body without a length."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class DownloadServer:
    """Serves `files` (path -> bytes) for GET and POST.

    etag / last_modified: validators sent with every answer (None: not
    sent). ranges False: Range is ignored. break_after: a list of byte
    counts; each answer takes the first one and closes the connection
    after that many body bytes. statuses: a list of statuses answered
    (without a body) before files are served again. chunked True: no
    Content-Length. rate: body bytes per second, 0 is fast. token: the
    Authorization header a request needs (else 401). hold: an Event;
    while it is not set a request gets no answer at all, not even the
    headers (a server that starts a conversion, a stalled connection)."""

    def __init__(self, files):
        self.files = dict(files)
        self.etag = '"v1"'
        self.last_modified = None
        self.ranges = True
        self.break_after = []
        self.statuses = []
        self.chunked = False
        self.rate = 0
        self.token = None
        self.hold = None
        self.requests = []    # (method, path, headers)
        self.bodies = []
        owner = self

        class Handler(_Handler):
            server_owner = owner

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True

    @property
    def url(self):
        host, port = self.httpd.server_address
        return f"http://{host}:{port}"

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def headers(self, index=-1):
        return {k.lower(): v for k, v in self.requests[index][2].items()}


class _Handler(BaseHTTPRequestHandler):
    server_owner = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        self.server_owner.bodies.append(self.rfile.read(length))
        self.do_GET()

    def _empty(self, status, extra=()):
        self.send_response(status)
        for name, value in extra:
            self.send_header(name, value)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        owner = self.server_owner
        owner.requests.append((self.command, self.path, dict(self.headers)))
        if owner.hold is not None:
            owner.hold.wait(30)
        if owner.token and self.headers.get("Authorization") != owner.token:
            return self._empty(401)
        if owner.statuses:
            return self._empty(owner.statuses.pop(0))
        data = owner.files.get(self.path.split("?")[0])
        if data is None:
            return self._empty(404)
        validators = [(name, value) for name, value in (
            ("ETag", owner.etag), ("Last-Modified", owner.last_modified))
            if value]
        start, status, extra = 0, 200, list(validators)
        spec = self.headers.get("Range")
        condition = self.headers.get("If-Range")
        fresh = condition is None or condition in (owner.etag,
                                                   owner.last_modified)
        if owner.ranges and spec and spec.startswith("bytes=") and fresh:
            start = int(spec[6:].partition("-")[0])
            if start >= len(data):
                return self._empty(416, [("Content-Range",
                                          f"bytes */{len(data)}")])
            status = 206
            extra.append(("Content-Range",
                          f"bytes {start}-{len(data) - 1}/{len(data)}"))
        body = data[start:]
        self.send_response(status)
        for name, value in extra:
            self.send_header(name, value)
        if owner.chunked:
            self.send_header("Connection", "close")
            self.close_connection = True
        else:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if owner.break_after:
            body = body[:owner.break_after.pop(0)]
            self.close_connection = True
        try:
            if owner.rate:
                step = max(1, owner.rate // 20)
                for i in range(0, len(body), step):
                    self.wfile.write(body[i:i + step])
                    self.wfile.flush()
                    time.sleep(0.05)
            else:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass
