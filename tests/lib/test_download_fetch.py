"""download_fetch.fetch() through the real http.Client against a file
server that breaks connections, ignores ranges and changes files."""
import json
import os
import threading
import time
from pathlib import Path

import pytest
from gi.repository import Gio, GLib

from download_server import DownloadServer
from phosh_toolkit import download_fetch
from phosh_toolkit.download_fetch import (CANCELLED, EXISTS, INCOMPLETE, SIZE, SPACE,
                                          DownloadError, discard, fetch,
                                          part_path)
from phosh_toolkit.http import (AUTH, CERTIFICATE_REQUIRED, NETWORK,
                                PROXY_LOGIN, SERVER, Client, HttpError)

DATA = bytes(range(256)) * 2048    # 512 KiB
HALF = len(DATA) // 2


@pytest.fixture
def files():
    s = DownloadServer({"/song": DATA}).start()
    yield s
    s.stop()


def opener(server, path="/song", method="GET", body=None):
    http = Client("Test/1.0 (+https://example.org)")

    def open_request(headers, cancellable=None):
        return http.open(method, server.url + path, headers, body,
                         cancellable=cancellable)
    return open_request


def broken(server, target, **kwargs):
    """A first attempt that loses the connection after half the file."""
    server.break_after = [HALF]
    with pytest.raises((HttpError, DownloadError)) as e:
        fetch(opener(server), target, **kwargs)
    assert e.value.kind in (NETWORK, INCOMPLETE)
    assert not target.exists()
    return part_path(target).stat().st_size


def test_downloads_a_file_and_leaves_nothing_else(files, tmp_path):
    target = tmp_path / "songs" / "a.flac"
    seen = []
    size = fetch(opener(files), target,
                 progress=lambda done, total: seen.append((done, total)))
    assert size == len(DATA)
    assert target.read_bytes() == DATA
    assert sorted(p.name for p in target.parent.iterdir()) == ["a.flac"]
    assert seen[-1] == (len(DATA), len(DATA))
    assert files.headers()["accept-encoding"] == "identity"
    assert "range" not in files.headers()


def test_continues_after_a_broken_connection(files, tmp_path):
    target = tmp_path / "a.flac"
    have = broken(files, target)
    assert 0 < have <= HALF
    assert fetch(opener(files), target) == len(DATA)
    assert target.read_bytes() == DATA
    assert files.headers()["range"] == f"bytes={have}-"
    assert files.headers()["if-range"] == '"v1"'
    assert not part_path(target).exists()


def test_starts_again_when_the_file_changed(files, tmp_path):
    target = tmp_path / "a.flac"
    broken(files, target)
    new = bytes(reversed(DATA))
    files.files["/song"], files.etag = new, '"v2"'
    assert fetch(opener(files), target) == len(new)
    assert target.read_bytes() == new


def test_last_modified_is_a_validator_too(files, tmp_path):
    files.etag, files.last_modified = None, "Wed, 25 Nov 2026 10:00:00 GMT"
    target = tmp_path / "a.flac"
    broken(files, target)
    fetch(opener(files), target)
    assert files.headers()["if-range"] == files.last_modified
    assert target.read_bytes() == DATA


def test_without_validator_and_size_it_starts_again(files, tmp_path):
    files.etag = None
    target = tmp_path / "a.flac"
    broken(files, target)
    fetch(opener(files), target)
    assert "range" not in files.headers()
    assert target.read_bytes() == DATA


def test_a_known_size_allows_resuming_without_validator(files, tmp_path):
    files.etag = None
    target = tmp_path / "a.flac"
    have = broken(files, target, size=len(DATA))
    fetch(opener(files), target, size=len(DATA))
    assert files.headers()["range"] == f"bytes={have}-"
    assert target.read_bytes() == DATA


def test_a_server_without_ranges_sends_everything_again(files, tmp_path):
    target = tmp_path / "a.flac"
    broken(files, target)
    files.ranges = False
    fetch(opener(files), target)
    assert target.read_bytes() == DATA


def test_not_resumable_never_asks_for_a_range(files, tmp_path):
    target = tmp_path / "a.mkv"
    broken(files, target, resumable=False)
    fetch(opener(files), target, resumable=False)
    assert "range" not in files.headers()
    assert target.read_bytes() == DATA


def test_another_length_than_expected_is_refused(files, tmp_path):
    target = tmp_path / "a.flac"
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, size=len(DATA) + 1)
    assert e.value.kind == SIZE
    assert not target.exists()


def test_a_complete_part_is_finished_without_a_body(files, tmp_path):
    target = tmp_path / "a.flac"
    broken(files, target, size=len(DATA))
    part_path(target).write_bytes(DATA)     # all of it arrived after all
    assert fetch(opener(files), target, size=len(DATA)) == len(DATA)
    assert files.headers()["range"] == f"bytes={len(DATA)}-"
    assert target.read_bytes() == DATA


def test_a_part_longer_than_the_file_starts_again(files, tmp_path):
    target = tmp_path / "a.flac"
    broken(files, target)
    part_path(target).write_bytes(DATA + b"more")
    assert fetch(opener(files), target) == len(DATA)
    assert target.read_bytes() == DATA


def test_cancel_keeps_the_part(files, tmp_path):
    files.rate = 200_000
    target = tmp_path / "a.flac"
    cancellable = Gio.Cancellable()

    def progress(done, total):
        cancellable.cancel()
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, cancellable, progress)
    assert e.value.kind == CANCELLED
    assert 0 < part_path(target).stat().st_size < len(DATA)
    discard(target)
    assert list(tmp_path.iterdir()) == []


def test_cancel_ends_the_wait_for_the_headers(files, tmp_path):
    files.hold = threading.Event()
    target = tmp_path / "a.flac"
    cancellable = Gio.Cancellable()

    def cancel_once_sent():
        # Not before the send: that would test an already cancelled one.
        while not files.requests:
            time.sleep(0.01)
        cancellable.cancel()
    threading.Thread(target=cancel_once_sent, daemon=True).start()
    started = time.monotonic()
    try:
        with pytest.raises(DownloadError) as e:
            fetch(opener(files), target, cancellable)
    finally:
        files.hold.set()
    assert e.value.kind == CANCELLED
    assert time.monotonic() - started < 5
    assert list(tmp_path.iterdir()) == []


def test_cancel_ends_the_wait_for_an_error_page(tmp_path):
    # A 403 whose body does not come: it is read to tell a certificate
    # page from another error.
    read, write = os.pipe()
    stream = Gio.UnixInputStream.new(read, True)
    cancellable = Gio.Cancellable()
    threading.Timer(0.3, cancellable.cancel).start()
    # Without the cancel the read would wait for ever: a late byte ends it.
    late = threading.Timer(10, os.write, (write, b"x"))
    late.start()
    started = time.monotonic()
    try:
        with pytest.raises(DownloadError) as e:
            fetch(lambda headers, cancellable=None: (403, {}, stream),
                  tmp_path / "a.flac", cancellable)
    finally:
        late.cancel()
        os.close(write)
    assert e.value.kind == CANCELLED
    assert time.monotonic() - started < 5


def test_a_request_without_a_cancellable_argument_still_works(
        files, tmp_path):
    http = Client("Test/1.0 (+https://example.org)")
    target = tmp_path / "a.flac"
    assert fetch(lambda headers: http.open("GET", files.url + "/song",
                                           headers),
                 target, Gio.Cancellable()) == len(DATA)


def test_no_room_before_the_first_byte(files, tmp_path):
    target = tmp_path / "a.flac"
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, room=lambda needed: len(DATA) - 100)
    assert (e.value.kind, e.value.missing) == (SPACE, 100)
    assert not part_path(target).exists()
    assert fetch(opener(files), target,
                 room=lambda needed: len(DATA)) == len(DATA)


def test_no_length_stops_when_the_room_ends(files, tmp_path):
    files.chunked = True
    target = tmp_path / "a.mkv"
    written = [0]

    def progress(done, total):
        assert total is None
        written[0] = done
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, progress=progress, resumable=False,
              room=lambda needed: 100_000 - written[0])
    assert e.value.kind == SPACE
    assert written[0] <= 100_000
    assert not target.exists()


def test_no_length_is_complete_at_the_end_of_the_body(files, tmp_path):
    files.chunked = True
    target = tmp_path / "a.mkv"
    assert fetch(opener(files), target, resumable=False) == len(DATA)
    assert target.read_bytes() == DATA


def test_no_length_is_checked_against_the_expected_size(files, tmp_path):
    # A body that ends with the connection can be cut short unnoticed.
    files.chunked = True
    files.break_after = [HALF]
    target = tmp_path / "a.flac"
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, size=len(DATA))
    assert e.value.kind == INCOMPLETE
    assert not target.exists()
    assert part_path(target).stat().st_size == HALF
    assert fetch(opener(files), target, size=len(DATA)) == len(DATA)
    assert files.headers()["range"] == f"bytes={HALF}-"
    assert target.read_bytes() == DATA
    other = tmp_path / "b.flac"
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), other, size=HALF)
    assert e.value.kind == SIZE
    assert not other.exists()


def test_errors_of_the_server(files, tmp_path):
    target = tmp_path / "a.flac"
    files.token = "Bearer good"
    with pytest.raises(HttpError) as e:
        fetch(opener(files), target)
    assert e.value.kind == AUTH
    files.token = None
    with pytest.raises(HttpError) as e:
        fetch(opener(files, "/missing"), target)
    assert (e.value.kind, e.value.status) == (SERVER, 404)
    assert list(tmp_path.iterdir()) == []


def test_credentials_go_in_the_body_and_not_into_files(files, tmp_path):
    target = tmp_path / "a.flac"
    fetch(opener(files, method="POST", body=b"u=robin&p=secret"), target)
    assert files.bodies == [b"u=robin&p=secret"]
    assert files.requests[-1][0] == "POST"
    assert target.read_bytes() == DATA
    for path in tmp_path.iterdir():
        assert b"secret" not in path.read_bytes()


def test_two_downloads_at_once_do_not_share_a_connection_state(files,
                                                               tmp_path):
    files.files["/other"] = DATA[::-1]
    results = {}

    def work(name, path):
        results[name] = fetch(opener(files, path), tmp_path / name)
    threads = [threading.Thread(target=work, args=("a", "/song")),
               threading.Thread(target=work, args=("b", "/other"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert (tmp_path / "a").read_bytes() == DATA
    assert (tmp_path / "b").read_bytes() == DATA[::-1]


def test_a_link_in_place_of_the_part_is_not_written_through(files, tmp_path):
    outside = tmp_path / "outside"
    outside.write_bytes(b"mine")
    target = tmp_path / "d" / "a.flac"
    target.parent.mkdir()
    part_path(target).symlink_to(outside)
    assert fetch(opener(files), target) == len(DATA)
    assert outside.read_bytes() == b"mine"
    assert target.read_bytes() == DATA and not target.is_symlink()
    # Also not when the link looks like a part to continue.
    other = tmp_path / "d" / "b.flac"
    outside.write_bytes(DATA[:HALF])
    part_path(other).symlink_to(outside)
    Path(f"{part_path(other)}.json").write_text(
        json.dumps({"validator": files.etag, "total": len(DATA)}))
    with pytest.raises(OSError):
        fetch(opener(files), other)
    assert outside.read_bytes() == DATA[:HALF]
    assert not other.exists()


def test_a_known_length_stops_when_the_room_ends_meanwhile(files, tmp_path):
    # Another download or app took the room after the first check.
    target = tmp_path / "a.flac"
    asked = []

    def room(needed):
        asked.append(1)
        return len(DATA) if len(asked) == 1 else 0
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, room=room)
    assert e.value.kind == SPACE
    assert not target.exists()


def test_a_restart_removes_the_part_before_the_new_validator(
        files, tmp_path, monkeypatch):
    # A crash between the two must not pair old bytes with the new
    # validator: the next attempt would continue the wrong file.
    target = tmp_path / "a.flac"
    files.break_after = [HALF]
    with pytest.raises(HttpError):
        fetch(opener(files), target)
    assert part_path(target).stat().st_size == HALF
    files.etag = '"v2"'
    seen = []
    write = download_fetch._write_state

    def crash(path, validator, total):
        write(path, validator, total)
        seen.append((validator, part_path(target).exists()))
        raise RuntimeError("crash")
    monkeypatch.setattr(download_fetch, "_write_state", crash)
    with pytest.raises(RuntimeError):
        fetch(opener(files), target)
    assert seen == [('"v2"', False)]


def answer(status, headers, body=b""):
    """An open_request that answers once without a server."""
    def open_request(_headers):
        return status, headers, Gio.MemoryInputStream.new_from_bytes(
            GLib.Bytes.new(body))
    return open_request


class Broken:
    """A body that ends in a GLib error after its first chunk."""

    def __init__(self, error):
        self.error, self.sent = error, False

    def read_bytes(self, count, cancellable):
        if self.sent:
            raise self.error
        self.sent = True
        return GLib.Bytes.new(DATA[:count])

    def close(self, cancellable):
        pass


def test_a_tls_error_in_the_body_is_a_broken_connection(tmp_path):
    # GnuTLS reports a connection that ends without close_notify in the
    # TLS domain; it must be retried, not stop the queue as a TLS error.
    error = GLib.Error.new_literal(Gio.tls_error_quark(),
                                   "TLS connection closed unexpectedly",
                                   Gio.TlsError.EOF)
    target = tmp_path / "a.flac"
    with pytest.raises(HttpError) as e:
        fetch(lambda headers: (200, {"Content-Length": str(len(DATA))},
                               Broken(error)), target)
    assert e.value.kind == NETWORK
    assert part_path(target).stat().st_size > 0


def test_a_login_page_is_not_saved_as_the_file(tmp_path):
    target = tmp_path / "a.flac"
    with pytest.raises(HttpError) as e:
        fetch(answer(200, {"Content-Type": "text/html; charset=utf-8"},
                     b"<html>Sign in</html>"), target)
    assert e.value.kind == PROXY_LOGIN
    assert list(tmp_path.iterdir()) == []


def test_a_certificate_page_and_a_basic_challenge_are_recognised(tmp_path):
    target = tmp_path / "a.flac"
    with pytest.raises(HttpError) as e:
        fetch(answer(400, {}, b"<h1>No required SSL certificate was sent"
                     b"</h1>"), target)
    assert (e.value.kind, e.value.status) == (CERTIFICATE_REQUIRED, 400)
    with pytest.raises(HttpError) as e:
        fetch(answer(401, {"WWW-Authenticate": 'Basic realm="pangolin"'}),
              target)
    assert e.value.kind == AUTH and e.value.wants_basic
    with pytest.raises(HttpError) as e:
        fetch(answer(403, {}, b"Forbidden"), target)
    assert (e.value.kind, e.value.status) == (SERVER, 403)


def test_the_state_file_is_private(files, tmp_path):
    target = tmp_path / "a.flac"
    broken(files, target)
    state = Path(f"{part_path(target)}.json")
    assert state.stat().st_mode & 0o777 == 0o600
    Path(f"{state}.tmp").write_text("{}")
    discard(target)
    assert list(tmp_path.iterdir()) == []


@pytest.fixture(params=["link", "no-link"])
def links(request, monkeypatch):
    """Both ways to publish: hard link, and a file system without."""
    if request.param == "no-link":
        def refuse(*args, **kwargs):
            raise PermissionError(1, "Operation not permitted")
        monkeypatch.setattr(os, "link", refuse)
    return request.param


def test_a_free_target_is_published_without_overwrite(files, tmp_path, links):
    target = tmp_path / "a.flac"
    assert fetch(opener(files), target, overwrite=False) == len(DATA)
    assert target.read_bytes() == DATA
    assert not part_path(target).exists()


def test_a_file_at_the_target_is_kept(files, tmp_path, links):
    target = tmp_path / "a.flac"
    target.write_bytes(b"the user's own file")
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, overwrite=False)
    assert e.value.kind == EXISTS
    assert target.read_bytes() == b"the user's own file"
    assert part_path(target).read_bytes() == DATA    # kept, complete


def test_the_kept_part_is_published_when_the_name_is_free(files, tmp_path):
    target = tmp_path / "a.flac"
    target.write_bytes(b"other")
    with pytest.raises(DownloadError):
        fetch(opener(files), target, size=len(DATA), overwrite=False)
    target.unlink()
    assert fetch(opener(files), target, size=len(DATA),
                 overwrite=False) == len(DATA)
    assert target.read_bytes() == DATA


def test_overwrite_is_the_default(files, tmp_path):
    target = tmp_path / "a.flac"
    target.write_bytes(b"old")
    fetch(opener(files), target)
    assert target.read_bytes() == DATA
