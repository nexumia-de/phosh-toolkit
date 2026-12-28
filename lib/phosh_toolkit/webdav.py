"""One local file into a WebDAV folder (RFC 4918): PROPFIND, MKCOL, PUT
to a hidden part, MOVE without overwriting (phosh-toolkit
docs/uploads.md). No threads, no address, no credentials: `send` is the
app's request function (upload_channel.Folder). No GTK."""
import os
import stat as stat_module
import xml.etree.ElementTree as ElementTree
from posixpath import dirname
from posixpath import join as join_path

from gi.repository import Gio, GLib

from phosh_toolkit.http import CANCELLED as HTTP_CANCELLED
from phosh_toolkit.http import SERVER, HttpError, proxy_login

# UploadError kinds.
EXISTS = "exists"        # another file is at the target: never replaced
SOURCE = "source"        # the local file is gone or unreadable
SIZE = "size"            # the server holds another length than was sent
CANCELLED = "cancelled"  # stopped, paused, cancelled or network condition
TARGET = "target"        # a target path that is not below the folder

_DAV = "{DAV:}"
_PROPFIND = (b'<?xml version="1.0" encoding="utf-8"?>'
             b'<propfind xmlns="DAV:"><prop><resourcetype/>'
             b'<getcontentlength/></prop></propfind>')
XML = 'application/xml; charset="utf-8"'


class UploadError(Exception):
    def __init__(self, kind, message):
        super().__init__(message)
        self.kind = kind


class Entry:
    """What PROPFIND says about a path."""

    def __init__(self, folder, length):
        self.folder = folder
        self.length = length


def check_target(target):
    """`target` as a clean relative path; raises UploadError TARGET for
    one that is empty, absolute or has `.`/`..` or empty parts."""
    parts = (target or "").split("/")
    if not target or any(part in ("", ".", "..") for part in parts) or \
            any("\0" in part for part in parts):
        raise UploadError(TARGET, "Not a path below the upload folder")
    return target


def part_path(target):
    """The hidden name a file is sent to before it gets its own: no
    scanner takes `.<name>.part` for a song or a film."""
    head, _, name = target.rpartition("/")
    return join_path(head, f".{name}.part")


def _status(error, *statuses):
    return isinstance(error, HttpError) and error.kind == SERVER and \
        error.status in statuses


def _call(send, method, path, headers, body=None, ok=None, **kwargs):
    """send()'s answer; with `ok` (statuses) any other status raises
    HttpError SERVER, also a redirect, which is never followed."""
    try:
        response = send(method, path, headers, body, **kwargs)
    except HttpError as e:
        if e.kind == HTTP_CANCELLED:
            raise UploadError(CANCELLED, "Cancelled") from None
        raise
    if ok is not None and response.status not in ok:
        if _content_type(response).startswith("text/html"):
            raise proxy_login("")
        raise HttpError(SERVER, f"Server error {response.status}",
                        response.status, headers=response.headers,
                        body=response.body)
    return response


def _content_type(response):
    for name, value in response.headers.items():
        if name.lower() == "content-type":
            return value.lower()
    return ""


def stat(send, path, cancellable=None):
    """Entry for `path` ("" is the folder itself), or None if there is
    nothing. Raises HttpError (proxy-login for a web page instead of an
    answer) or UploadError CANCELLED."""
    try:
        response = _call(send, "PROPFIND", path,
                         {"Depth": "0", "Content-Type": XML}, _PROPFIND,
                         cancellable=cancellable)
    except HttpError as e:
        if _status(e, 404):
            return None
        raise
    if response.status != 207:
        if _content_type(response).startswith("text/html"):
            # A proxy's login page, reached through a redirect.
            raise proxy_login("")
        raise HttpError(SERVER, f"Not a WebDAV folder (answer "
                        f"{response.status})", response.status,
                        headers=response.headers, body=response.body)
    return parse(response.body)


def parse(body):
    """Entry from the 207 body of a PROPFIND with Depth 0."""
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        raise HttpError(SERVER, "Not a WebDAV answer") from None
    for propstat in root.iter(_DAV + "propstat"):
        status = propstat.findtext(_DAV + "status") or ""
        if " 200 " not in f"{status} ":
            continue
        prop = propstat.find(_DAV + "prop")
        if prop is None:
            continue
        kind = prop.find(_DAV + "resourcetype")
        folder = kind is not None and kind.find(_DAV + "collection") is not None
        text = (prop.findtext(_DAV + "getcontentlength") or "").strip()
        return Entry(folder, int(text) if text.isdigit() else None)
    raise HttpError(SERVER, "Not a WebDAV answer")


def make_folders(send, folder, cancellable=None):
    """Create `folder` and the folders above it that are missing."""
    parts = folder.split("/") if folder else []
    for n in range(1, len(parts) + 1):
        path = "/".join(parts[:n])
        try:
            _call(send, "MKCOL", path, {}, ok=(200, 201, 204),
                  cancellable=cancellable)
        except HttpError as e:
            if not _status(e, 405):     # 405: it is there already
                raise


def delete(send, path, cancellable=None):
    """Remove `path` if it is there; False if that failed."""
    try:
        _call(send, "DELETE", path, {}, cancellable=cancellable)
    except HttpError as e:
        return _status(e, 404)
    except UploadError:
        return False
    return True


def _open(source):
    """(Gio input stream, length) of the local file."""
    try:
        info = os.stat(source)
    except OSError as e:
        raise UploadError(SOURCE, f"The file is gone: {e.strerror}") from None
    if not stat_module.S_ISREG(info.st_mode):
        raise UploadError(SOURCE, "Not a file")
    try:
        stream = Gio.File.new_for_path(str(source)).read(None)
    except GLib.Error as e:
        raise UploadError(SOURCE, f"The file can't be read: {e.message}") \
            from None
    return stream, info.st_size


def _put(send, path, source, progress, cancellable):
    stream, length = _open(source)
    sent = [0]

    def wrote(size):
        sent[0] += size
        if progress is not None:
            progress(sent[0], length)

    try:
        _call(send, "PUT", path, {}, stream, ok=(200, 201, 204),
              length=length, progress=wrote, cancellable=cancellable)
    finally:
        stream.close(None)
    return length


def upload(send, target, source, cancellable=None, progress=None):
    """Send the local file `source` to `target` (a path below the
    folder). Returns (length, skipped): skipped is True when a file of
    the same length was there already and nothing was sent.

    A file of another length (or a folder) at the target is never
    replaced: UploadError EXISTS. The body goes to the hidden part first,
    its length is checked with PROPFIND and only then it is moved to the
    target with `Overwrite: F`, so the server's scan never sees half a
    file. Raises UploadError or HttpError; `progress(sent, length)` is
    called while the body is written."""
    check_target(target)
    try:
        length = os.stat(source).st_size
    except OSError as e:
        raise UploadError(SOURCE, f"The file is gone: {e.strerror}") from None
    found = stat(send, target, cancellable)
    if found is not None:
        if not found.folder and found.length == length:
            return length, True
        raise UploadError(EXISTS, f"{target.rpartition('/')[2]} is on the "
                          "server already")
    part = part_path(target)
    try:
        length = _put(send, part, source, progress, cancellable)
    except HttpError as e:
        # A folder on the way is missing: 409 (RFC 4918 9.7.1), 404 from
        # some servers. Where the upload folder itself is missing, MKCOL
        # fails with 409 and that is the error.
        if not _status(e, 404, 409):
            raise
        make_folders(send, dirname(target), cancellable)
        length = _put(send, part, source, progress, cancellable)
    sent = stat(send, part, cancellable)
    if sent is None or sent.folder or sent.length != length:
        delete(send, part, cancellable)
        have = "nothing" if sent is None else f"{sent.length} bytes"
        raise UploadError(SIZE, f"The server holds {have} of {length}")
    try:
        _call(send, "MOVE", part, {"Destination": target, "Overwrite": "F"},
              ok=(201, 204), cancellable=cancellable)
    except HttpError as e:
        if not _status(e, 412):     # 412: the target was taken meanwhile
            raise
        delete(send, part, cancellable)
        raise UploadError(EXISTS, f"{target.rpartition('/')[2]} is on the "
                          "server already") from None
    # A server that kept the body of an earlier, broken attempt may have
    # written it over the part meanwhile. The file at the target is ours
    # (moved there without overwriting), so a wrong one goes again.
    moved = stat(send, target, cancellable)
    if moved is None or moved.folder or moved.length != length:
        delete(send, target, cancellable)
        raise UploadError(SIZE, "The file changed on the server while it "
                          "was moved into place")
    return length, False
