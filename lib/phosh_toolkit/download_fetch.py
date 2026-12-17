"""Download one file: written to the hidden ".<name>.part", continued
with Range after a broken connection, checked against its length and
renamed when complete (phosh-toolkit docs/downloads.md). The caller
opens the request, so this module never sees an address, credentials or
a certificate.
No GTK."""
import inspect
import json
import os
from pathlib import Path

from gi.repository import Gio, GLib

from phosh_toolkit import http
from phosh_toolkit.download_publish import publish_new
from phosh_toolkit.http import (
    AUTH,
    CERTIFICATE_REQUIRED,
    NETWORK,
    PROXY_LOGIN,
    SERVER,
    HttpError,
    is_certificate_page,
)

CHUNK = 64 * 1024

# DownloadError.kind
CANCELLED = "cancelled"
SPACE = "space"            # no room left; `missing` bytes, if known
SIZE = "size"              # the server's length is not the expected one
INCOMPLETE = "incomplete"  # the body ended before its length
EXISTS = "exists"          # another file is at the target; the part stays


class DownloadError(Exception):
    def __init__(self, kind, message, missing=0):
        super().__init__(message)
        self.kind = kind
        self.missing = missing


def part_path(target):
    """The unfinished file: hidden (".<name>.part"), so players and
    scanners that read the user's folder skip it."""
    target = Path(target)
    return target.with_name(f".{target.name}.part")


def _state_path(target):
    return Path(f"{part_path(target)}.json")


def discard(target):
    """Remove what an unfinished download of `target` left behind."""
    state = _state_path(target)
    for path in (part_path(target), state, Path(f"{state}.tmp")):
        path.unlink(missing_ok=True)


def call(open_request, cancellable, *args):
    """open_request(*args, cancellable=cancellable) if the function takes
    a `cancellable` argument (or **kwargs), else open_request(*args): an
    app that does not pass it on has requests that end only at the
    session's timeout when cancelled. A cancelled request is
    DownloadError `CANCELLED`."""
    try:
        takes = any(p.name == "cancellable" or p.kind is p.VAR_KEYWORD
                    for p in inspect.signature(open_request)
                    .parameters.values())
    except (TypeError, ValueError):
        takes = False
    try:
        if takes:
            return open_request(*args, cancellable=cancellable)
        return open_request(*args)
    except HttpError as e:
        if e.kind == http.CANCELLED:
            raise DownloadError(CANCELLED, "Cancelled") from None
        raise


def fetch(open_request, target, cancellable=None, progress=None, size=None,
          resumable=True, room=None, overwrite=True, publishing=None):
    """Download to `target` and return its size in bytes.

    `open_request(headers, cancellable=None)` makes the already
    authenticated request with these extra headers and returns (status,
    headers, input stream), as http.Client.open() does. It should pass
    `cancellable` on to `open()`, so that cancelling also ends the wait
    for the headers; a function without that argument is called with
    `headers` only. `size` is the exact length if the caller
    knows it; an answer of another length is refused. `resumable` False
    is for an answer that differs between requests (a live conversion):
    it always starts again. `room()` returns how many bytes may still be
    written, or None for no limit. `overwrite` False (a folder of the
    user's) never replaces a file at `target`: DownloadError kind
    `exists`, and the complete part stays, so the file can be
    published later without a new download. `publishing()` is called
    right before the part is published, so the caller can record that
    a file at `target` afterwards is its own. `progress(done, total)` is called
    after every chunk; total is None if the server sends no length.

    Raises DownloadError, or http.HttpError for a failed request."""
    target = Path(target)
    part, state_path = part_path(target), _state_path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    offset, state = _resume_point(part, state_path, size, resumable)
    headers = {"Accept-Encoding": "identity"}
    if offset:
        headers["Range"] = f"bytes={offset}-"
        if state.get("validator"):
            headers["If-Range"] = state["validator"]
    status, response, stream = call(open_request, cancellable, headers)
    status = int(status)    # libsoup's is an enum
    try:
        if status == 416 and offset:
            # Nothing after the part: it is complete, or it belongs to
            # another version of the file.
            if offset == (size if size is not None else state.get("total")):
                return _finish(part, state_path, target, overwrite, publishing)
            stream.close(None)
            discard(target)
            return fetch(open_request, target, cancellable, progress, size,
                         resumable, room, overwrite, publishing)
        offset, total = _answer(status, response, stream, offset,
                                cancellable)
        if total is not None and size is not None and total != size:
            raise DownloadError(SIZE, f"The server sends {total} bytes, "
                                f"expected {size}")
        if not offset:
            # Starting again: the old part goes before the room check
            # (it takes none then) and before the new validator is
            # saved, so that a crash in between cannot pair them.
            part.unlink(missing_ok=True)
        _check_room(room, None if total is None else total - offset)
        validator = _validator(response)
        if offset and not validator:
            validator = state.get("validator") or ""   # a bare 206
        _write_state(state_path, validator, total)
        done = _copy(stream, part, offset, total, cancellable, progress, room)
    finally:
        try:
            stream.close(None)
        except GLib.Error:
            pass
    # A body without a length is checked against the caller's.
    expected = total if total is not None else size
    if expected is not None and done > expected:
        raise DownloadError(SIZE, f"The server sent {done} bytes, "
                            f"expected {expected}")
    if expected is not None and done != expected:
        if not resumable:
            discard(target)
        raise DownloadError(INCOMPLETE, f"Got {done} of {expected} bytes")
    return _finish(part, state_path, target, overwrite, publishing)


def _resume_point(part, state_path, size, resumable):
    """(offset, saved state) to continue from; (0, {}) to start again."""
    try:
        offset = part.stat().st_size
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        offset, state = 0, {}
    # Without a validator only a known length can tell that the part and
    # the rest belong to the same file.
    trusted = isinstance(state, dict) and (state.get("validator") or
                                           size is not None)
    if not resumable or not offset or not trusted or \
            (size is not None and offset > size):
        part.unlink(missing_ok=True)
        state_path.unlink(missing_ok=True)
        return 0, {}
    return offset, state


def _answer(status, headers, stream, offset, cancellable=None):
    """(offset to write at, total length or None) for an answer. The
    same checks as http.Client.request(), which the engine cannot use."""
    if status == 401:
        raise HttpError(AUTH, "Signed out by the server", status,
                        challenge=_get(headers, "WWW-Authenticate") or "")
    if status in (400, 403) and is_certificate_page(_head(stream, cancellable)):
        raise HttpError(CERTIFICATE_REQUIRED,
                        "The server asks for a client certificate", status)
    if status in (200, 206) and \
            (_get(headers, "Content-Type") or "").startswith("text/html"):
        # A file to download is never a web page: a proxy's login page,
        # usually reached through a redirect. Not saved as the file.
        raise HttpError(PROXY_LOGIN, "The proxy in front of the server asks "
                        "for its own login", status)
    if status == 206 and offset:
        first, total = _content_range(_get(headers, "Content-Range"))
        if first != offset:
            raise HttpError(SERVER, "The server sent another range than "
                            "asked for", status)
        return offset, total
    if status != 200:
        raise HttpError(SERVER, f"Server error {status}", status)
    # 200 to a Range request: the file changed (If-Range) or the server
    # knows no ranges. Start again with this answer.
    length = _get(headers, "Content-Length")
    return 0, int(length) if length and length.isdigit() else None


def _head(stream, cancellable=None):
    """The start of an error page, for is_certificate_page()."""
    try:
        return stream.read_bytes(2000, cancellable).get_data() or b""
    except GLib.Error as e:
        if e.matches(Gio.io_error_quark(), Gio.IOErrorEnum.CANCELLED):
            raise DownloadError(CANCELLED, "Cancelled") from None
        return b""


def _content_range(value):
    """(first byte, total or None) of "bytes 10-99/100"; (None, None)."""
    try:
        unit, _, rest = (value or "").strip().partition(" ")
        span, _, total = rest.partition("/")
        if unit != "bytes":
            return None, None
        return int(span.partition("-")[0]), \
            None if total.strip() == "*" else int(total)
    except ValueError:
        return None, None


def _validator(headers):
    """What If-Range takes: a strong ETag, else Last-Modified."""
    etag = _get(headers, "ETag")
    if etag and not etag.startswith("W/"):
        return etag
    return _get(headers, "Last-Modified") or ""


def _check_room(room, needed):
    if room is None:
        return
    left = room()
    if left is None:
        return
    if left <= 0 or (needed is not None and needed > left):
        missing = max(0, (needed or 0) - max(left, 0))
        raise DownloadError(SPACE, "Not enough space for this download",
                            missing)


def _copy(stream, part, offset, total, cancellable, progress, room):
    """Append the body to `part` from `offset`; the bytes it then has."""
    done = offset
    # 0600: private data, like the other files the package writes.
    # O_NOFOLLOW: a symbolic link in place of the part is not written
    # through (it could point outside the downloads directory).
    fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as f:
        f.truncate(offset)
        f.seek(offset)
        try:
            while True:
                try:
                    data = stream.read_bytes(CHUNK, cancellable).get_data()
                except GLib.Error as e:
                    if e.matches(Gio.io_error_quark(),
                                 Gio.IOErrorEnum.CANCELLED):
                        raise DownloadError(CANCELLED, "Cancelled") from None
                    # The handshake is long done: whatever the domain
                    # (a TLS "closed unexpectedly" too), the connection
                    # broke and a retry continues it.
                    raise HttpError(NETWORK, f"Connection lost: {e.message}") \
                        from None
                if not data:
                    break
                # Also with a known length: another download or another
                # app may have taken the room since the first check.
                _check_room(room, len(data))
                f.write(data)
                done += len(data)
                if progress is not None:
                    progress(done, total)
        finally:
            # What is written stays for the next attempt.
            f.flush()
            os.fsync(f.fileno())
    return done


def _write_state(path, validator, total):
    tmp = Path(f"{path}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"validator": validator, "total": total}, f)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)


def _finish(part, state_path, target, overwrite=True, publishing=None):
    size = part.stat().st_size
    if publishing is not None:
        publishing()
    if overwrite:
        part.replace(target)
    else:
        try:
            publish_new(part, target)
        except FileExistsError:
            raise DownloadError(
                EXISTS, f"{target.name} exists already") from None
    state_path.unlink(missing_ok=True)
    _sync_directory(target.parent)
    return size


def _sync_directory(directory):
    """Make the rename last through a power cut."""
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def _get(headers, name):
    for key, value in headers.items():
        if key.lower() == name.lower():
            return value
    return None
