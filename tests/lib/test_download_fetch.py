"""download_fetch.fetch() through the real http.Client against a file
server that breaks connections, ignores ranges and changes files."""
import threading

import pytest
from gi.repository import Gio

from download_server import DownloadServer
from phosh_toolkit.download_fetch import (CANCELLED, INCOMPLETE, SIZE, SPACE,
                                          DownloadError, discard, fetch,
                                          part_path)
from phosh_toolkit.http import AUTH, NETWORK, SERVER, Client, HttpError

DATA = bytes(range(256)) * 2048    # 512 KiB
HALF = len(DATA) // 2


@pytest.fixture
def files():
    s = DownloadServer({"/song": DATA}).start()
    yield s
    s.stop()


def opener(server, path="/song", method="GET", body=None):
    http = Client("Test/1.0 (+https://example.org)")

    def open_request(headers):
        return http.open(method, server.url + path, headers, body)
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


def test_no_room_before_the_first_byte(files, tmp_path):
    target = tmp_path / "a.flac"
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, room=lambda: len(DATA) - 100)
    assert (e.value.kind, e.value.missing) == (SPACE, 100)
    assert not part_path(target).exists()
    assert fetch(opener(files), target, room=lambda: len(DATA)) == len(DATA)


def test_no_length_stops_when_the_room_ends(files, tmp_path):
    files.chunked = True
    target = tmp_path / "a.mkv"
    written = [0]

    def progress(done, total):
        assert total is None
        written[0] = done
    with pytest.raises(DownloadError) as e:
        fetch(opener(files), target, progress=progress, resumable=False,
              room=lambda: 100_000 - written[0])
    assert e.value.kind == SPACE
    assert written[0] <= 100_000
    assert not target.exists()


def test_no_length_is_complete_at_the_end_of_the_body(files, tmp_path):
    files.chunked = True
    target = tmp_path / "a.mkv"
    assert fetch(opener(files), target, resumable=False) == len(DATA)
    assert target.read_bytes() == DATA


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
