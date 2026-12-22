"""A WebDAV folder for the upload tests (PROPFIND Depth 0, PUT, MKCOL,
MOVE, DELETE over a directory), with faults on request: break a PUT half
way, keep fewer bytes than were sent, answer with an error first."""
import shutil
import threading
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

PREFIX = "/dav/"


class WebDavServer:
    """Serves the directory `root` below /dav/.

    auth: the Authorization header every request needs (else 401).
    break_put: byte counts; each PUT takes the first one and drops the
    connection after reading that many body bytes. short_put: bytes a PUT
    keeps fewer than it got. statuses: {method: [status, …]} answered
    (without a body) before that method works again. rate: body bytes a
    PUT reads per second, 0 is fast. read_only: every write is 403."""

    def __init__(self, root):
        self.root = Path(root)
        self.auth = None
        self.break_put = []
        self.short_put = 0
        self.statuses = {}
        self.rate = 0
        self.read_only = False
        self.requests = []      # (method, path, headers)
        owner = self

        class Handler(_Handler):
            server_owner = owner

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True

    @property
    def url(self):
        host, port = self.httpd.server_address
        return f"http://{host}:{port}{PREFIX.rstrip('/')}"

    def start(self):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def methods(self):
        return [method for method, _, _ in self.requests]


class _Handler(BaseHTTPRequestHandler):
    server_owner = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def _answer(self, status, body=b"", content_type="text/plain"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _path(self, url):
        path = unquote(urlsplit(url).path)
        if not path.startswith(PREFIX) and path != PREFIX.rstrip("/"):
            return None
        rest = path[len(PREFIX):].strip("/")
        target = (self.server_owner.root / rest).resolve()
        root = self.server_owner.root.resolve()
        return target if target == root or root in target.parents else None

    def _read_body(self, breakable=False):
        owner = self.server_owner
        length = int(self.headers.get("Content-Length") or 0)
        limit = owner.break_put.pop(0) if breakable and owner.break_put \
            else None
        data = b""
        while len(data) < length:
            step = min(65536, length - len(data))
            if owner.rate:
                step = min(step, max(1, owner.rate // 20))
            chunk = self.rfile.read(step)
            if not chunk:
                # The client went away: like nginx and rclone, an
                # incomplete body is thrown away, nothing is written.
                self.close_connection = True
                return None
            data += chunk
            if limit is not None and len(data) >= limit:
                self.close_connection = True
                self.connection.shutdown(2)
                return None
            if owner.rate:
                threading.Event().wait(0.05)
        return data

    def _start(self):
        """The path, or None after an answer was sent."""
        owner = self.server_owner
        owner.requests.append((self.command, self.path, dict(self.headers)))
        if owner.auth and self.headers.get("Authorization") != owner.auth:
            self._read_body()
            self._answer(401)
            return None
        waiting = owner.statuses.get(self.command)
        if waiting:
            self._read_body()
            self._answer(waiting.pop(0))
            return None
        path = self._path(self.path)
        if path is None:
            self._answer(403)
        return path

    def do_PROPFIND(self):
        path = self._start()
        if path is None:
            return
        self._read_body()
        if not path.exists():
            return self._answer(404)
        if path.is_dir():
            prop = "<D:resourcetype><D:collection/></D:resourcetype>"
        else:
            prop = (f"<D:resourcetype/><D:getcontentlength>"
                    f"{path.stat().st_size}</D:getcontentlength>")
        body = ('<?xml version="1.0" encoding="utf-8"?>'
                '<D:multistatus xmlns:D="DAV:"><D:response>'
                f'<D:href>{self.path}</D:href><D:propstat><D:prop>{prop}'
                f'<D:getlastmodified>{formatdate(usegmt=True)}'
                '</D:getlastmodified></D:prop>'
                '<D:status>HTTP/1.1 200 OK</D:status></D:propstat>'
                '</D:response></D:multistatus>').encode()
        self._answer(207, body, 'application/xml; charset="utf-8"')

    def do_PUT(self):
        path = self._start()
        if path is None:
            return
        data = self._read_body(breakable=True)
        if data is None:
            return      # connection dropped half way: nothing written
        if self.server_owner.read_only:
            return self._answer(403)
        if not path.parent.is_dir():
            return self._answer(409)
        if path.is_dir():
            return self._answer(405)
        existed = path.exists()
        keep = max(0, len(data) - self.server_owner.short_put)
        path.write_bytes(data[:keep])
        self._answer(204 if existed else 201)

    def do_MKCOL(self):
        path = self._start()
        if path is None:
            return
        self._read_body()
        if self.server_owner.read_only:
            return self._answer(403)
        if path.exists():
            return self._answer(405)
        if not path.parent.is_dir():
            return self._answer(409)
        path.mkdir()
        self._answer(201)

    def do_MOVE(self):
        path = self._start()
        if path is None:
            return
        destination = self._path(self.headers.get("Destination", ""))
        if destination is None or not path.exists():
            return self._answer(404 if destination else 400)
        if destination.exists() and self.headers.get("Overwrite") == "F":
            return self._answer(412)
        existed = destination.exists()
        path.replace(destination)
        self._answer(204 if existed else 201)

    def do_DELETE(self):
        path = self._start()
        if path is None:
            return
        if not path.exists():
            return self._answer(404)
        if path.is_dir():
            shutil.rmtree(path)
        else:
            path.unlink()
        self._answer(204)
