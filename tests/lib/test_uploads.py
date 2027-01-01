"""webdav.upload() and uploads.Uploader end to end: the real
http.Client, real files, a WebDAV folder that misbehaves. What this does
not prove: rclone or nginx as the server, a real phone's Wi-Fi."""
import json
import threading
import time

import pytest

from phosh_toolkit import upload_channel, webdav
from phosh_toolkit.download_queue import DONE, FAILED, PAUSED, QUEUED, Queue
from phosh_toolkit.http import AUTH, SERVER, Client, HttpError, basic_auth
from phosh_toolkit.keyring import Keyring
from phosh_toolkit.upload_queue import UploadJob
from phosh_toolkit.uploads import EXISTS, SOURCE, Uploader
from webdav_server import WebDavServer

DATA = bytes(range(256)) * 2048    # 512 KiB


@pytest.fixture
def dav(tmp_path):
    (tmp_path / "server").mkdir()
    server = WebDavServer(tmp_path / "server").start()
    yield server
    server.stop()


@pytest.fixture
def song(tmp_path):
    path = tmp_path / "song.flac"
    path.write_bytes(DATA)
    return path


def folder(dav, user="", password=""):
    return upload_channel.Folder(Client("test/1"), dav.url, user, password)


class Events:
    def __init__(self):
        self.seen = []
        self.lock = threading.Lock()

    def __call__(self, job):
        with self.lock:
            self.seen.append(job)

    def of(self, job_id, state=None):
        with self.lock:
            return [j for j in self.seen if j is not None and j.id == job_id
                    and state in (None, j.state)]


def wait_for(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.01)


def uploader(tmp_path, send, **kwargs):
    events = Events()
    queue = Queue(tmp_path / "state" / "uploads.json", job_type=UploadJob,
                  backoff=kwargs.pop("backoff", lambda n: 0.05))
    up = Uploader(tmp_path / "state", send, events, queue=queue)
    up.set_allowed(True)
    up.start()
    return up, events


# -- one file (webdav) ---------------------------------------------------


def test_upload_makes_the_folders_and_moves_the_part_into_place(dav, song):
    send = folder(dav)
    seen = []
    length, skipped = webdav.upload(send, "Ärzte/Best Of/01 Song #1.flac",
                                    song, progress=lambda s, t: seen.append(s))
    target = dav.root / "Ärzte" / "Best Of" / "01 Song #1.flac"
    assert (length, skipped) == (len(DATA), False)
    assert target.read_bytes() == DATA
    assert not (target.parent / ".01 Song #1.flac.part").exists()
    assert seen and seen[-1] == len(DATA)
    assert dav.methods() == ["PROPFIND", "PUT", "MKCOL", "MKCOL", "PUT",
                             "PROPFIND", "MOVE", "PROPFIND"]
    move = dav.requests[-2][2]
    assert move["Overwrite"] == "F"
    assert move["Destination"].startswith(dav.url + "/%C3%84rzte/Best%20Of/")


def test_a_file_of_the_same_size_is_skipped(dav, song):
    (dav.root / "a.flac").write_bytes(DATA[::-1])
    assert webdav.upload(folder(dav), "a.flac", song) == (len(DATA), True)
    assert dav.methods() == ["PROPFIND"]
    assert (dav.root / "a.flac").read_bytes() == DATA[::-1]


def test_another_file_at_the_target_is_never_replaced(dav, song):
    (dav.root / "a.flac").write_bytes(b"the user's own")
    with pytest.raises(webdav.UploadError) as e:
        webdav.upload(folder(dav), "a.flac", song)
    assert e.value.kind == webdav.EXISTS
    assert (dav.root / "a.flac").read_bytes() == b"the user's own"


def test_a_put_answered_404_makes_the_folders_too(dav, song):
    dav.statuses = {"PUT": [404]}
    assert webdav.upload(folder(dav), "A/B/a.flac", song) == (len(DATA), False)
    assert (dav.root / "A" / "B" / "a.flac").read_bytes() == song.read_bytes()


def test_a_missing_upload_folder_is_not_made(dav, song):
    with pytest.raises(HttpError) as e:
        webdav.upload(upload_channel.Folder(Client("t/1"), dav.url + "/none"),
                      "A/a.flac", song)
    assert e.value.status == 409
    assert not (dav.root / "none").exists()


def test_a_file_that_appears_during_the_upload_is_kept(dav, song):
    class Racing(upload_channel.Folder):
        def __call__(self, method, path, headers, *args, **kwargs):
            if method == "MOVE":
                (dav.root / "a.flac").write_bytes(b"other")
            return super().__call__(method, path, headers, *args, **kwargs)

    with pytest.raises(webdav.UploadError) as e:
        webdav.upload(Racing(Client("t/1"), dav.url), "a.flac", song)
    assert e.value.kind == webdav.EXISTS
    assert (dav.root / "a.flac").read_bytes() == b"other"
    assert not (dav.root / ".a.flac.part").exists()


def test_a_short_file_on_the_server_is_refused_and_removed(dav, song):
    dav.short_put = 10
    with pytest.raises(webdav.UploadError) as e:
        webdav.upload(folder(dav), "a.flac", song)
    assert e.value.kind == webdav.SIZE
    assert list(dav.root.iterdir()) == []


def test_a_part_written_over_before_the_move_is_not_kept(dav, song):
    class Stale(upload_channel.Folder):
        def __call__(self, method, path, headers, *args, **kwargs):
            if method == "MOVE":    # an earlier attempt's late body
                (dav.root / ".a.flac.part").write_bytes(DATA[:100])
            return super().__call__(method, path, headers, *args, **kwargs)

    with pytest.raises(webdav.UploadError) as e:
        webdav.upload(Stale(Client("t/1"), dav.url), "a.flac", song)
    assert e.value.kind == webdav.SIZE
    assert list(dav.root.iterdir()) == []


def test_targets_that_leave_the_folder_are_refused(dav, song):
    for target in ("", "/a", "../a", "a//b", "a/./b", "a/"):
        with pytest.raises(webdav.UploadError) as e:
            webdav.upload(folder(dav), target, song)
        assert e.value.kind == webdav.TARGET
    assert dav.requests == []


def test_a_missing_source_is_a_source_error(dav, tmp_path):
    with pytest.raises(webdav.UploadError) as e:
        webdav.upload(folder(dav), "a.flac", tmp_path / "gone.flac")
    assert e.value.kind == webdav.SOURCE


def test_basic_auth_goes_to_the_server_and_a_wrong_one_is_auth(dav, song):
    dav.auth = basic_auth("anna", "secret")
    with pytest.raises(HttpError) as e:
        webdav.upload(folder(dav, "anna", "wrong"), "a.flac", song)
    assert e.value.kind == AUTH
    webdav.upload(folder(dav, "anna", "secret"), "a.flac", song)
    assert (dav.root / "a.flac").read_bytes() == DATA


def test_cancel_ends_a_running_put(dav, song):
    from gi.repository import Gio
    dav.rate = 64 * 1024
    cancellable = Gio.Cancellable()
    threading.Timer(0.3, cancellable.cancel).start()
    started = time.monotonic()
    with pytest.raises(webdav.UploadError) as e:
        webdav.upload(folder(dav), "a.flac", song, cancellable)
    assert e.value.kind == webdav.CANCELLED
    assert time.monotonic() - started < 3
    assert not (dav.root / "a.flac").exists()


def test_check_tells_a_folder_from_a_file_and_nothing(dav):
    (dav.root / "file").write_bytes(b"x")
    (dav.root / "music").mkdir()
    upload_channel.Folder(Client("t/1"), dav.url + "/music").check()
    with pytest.raises(ValueError, match="a file"):
        upload_channel.Folder(Client("t/1"), dav.url + "/file").check()
    with pytest.raises(ValueError, match="no folder"):
        upload_channel.Folder(Client("t/1"), dav.url + "/none").check()


def test_a_web_page_instead_of_webdav_is_a_proxy_login():
    from phosh_toolkit.http import PROXY_LOGIN, Response

    def send(method, path, headers, body=None, **kwargs):
        return Response(200, {"Content-Type": "text/html"}, b"<html>")

    with pytest.raises(HttpError) as e:
        webdav.stat(send, "")
    assert e.value.kind == PROXY_LOGIN


def test_credentials_are_one_keyring_secret():
    keyring = Keyring("de.nexumia.Test", {upload_channel.KIND: "x"},
                      "PHOSH_TOOLKIT_TEST_KEYRING")
    credentials = upload_channel.Credentials(keyring)
    assert credentials.get() == ("", "")
    credentials.set("anna", "pa:ss")
    assert credentials.get() == ("anna", "pa:ss")
    credentials.set("", "")
    assert keyring.lookup(upload_channel.KIND) in (None, "")


# -- engine --------------------------------------------------------------


def test_uploads_run_in_order_and_leave_the_queue(dav, song, tmp_path):
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "A/1.flac", len(DATA)))
        up.add(UploadJob("2", str(song), "A/2.flac", len(DATA)))
        wait_for(lambda: events.of("1", DONE) and events.of("2", DONE))
    finally:
        up.stop()
    assert (dav.root / "A" / "2.flac").read_bytes() == DATA
    assert up.jobs() == []
    saved = json.loads((tmp_path / "state" / "uploads.json").read_text())
    assert saved["jobs"] == []


def test_many_uploads_are_queued_with_one_write(dav, song, tmp_path,
                                                monkeypatch):
    up, events = uploader(tmp_path, folder(dav))
    up.set_allowed(False)
    events.seen.clear()
    writes = []
    save = up.queue.save
    monkeypatch.setattr(up.queue, "save", lambda: writes.append(1) or save())
    jobs = [UploadJob(str(n), str(song), f"A/{n}.flac") for n in range(3)]
    try:
        with pytest.raises(webdav.UploadError):
            up.add_many([*jobs, UploadJob("x", str(song), "../x.flac")])
        assert (up.jobs(), writes, events.seen) == ([], [], [])
        assert up.add_many(jobs[:2]) == [True, True]
        assert up.add_many(jobs) == [False, False, True]
        assert len(writes) == 2
        assert [(job.id, job.state) for job in events.seen] == \
            [("0", QUEUED), ("1", QUEUED), ("2", QUEUED)]
        up.set_allowed(True)
        wait_for(lambda: all(events.of(job.id, DONE) for job in jobs))
    finally:
        up.stop()
    assert (dav.root / "A" / "2.flac").read_bytes() == DATA


def test_a_broken_connection_is_retried_from_the_start(dav, song, tmp_path):
    dav.break_put = [100_000]
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: events.of("1", DONE))
    finally:
        up.stop()
    # libsoup may send the PUT again by itself on the dropped connection,
    # with what is left of the stream: the length check after it takes
    # that body for what it is (removed, retried).
    assert (dav.root / "1.flac").read_bytes() == DATA
    assert dav.methods().count("PUT") >= 2
    assert [p.name for p in dav.root.iterdir()] == ["1.flac"]


def test_network_condition_lost_half_way_requeues(dav, song, tmp_path):
    dav.rate = 128 * 1024
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: any(j.done for j in events.of("1")))
        up.set_allowed(False)
        wait_for(lambda: up.get("1").state == QUEUED and up._running is None)
        assert up.get("1").attempts == 0
        assert not (dav.root / "1.flac").exists()
        dav.rate = 0
        up.set_allowed(True)
        wait_for(lambda: events.of("1", DONE))
    finally:
        up.stop()
    assert (dav.root / "1.flac").read_bytes() == DATA


def test_exists_and_source_fail_at_once(dav, song, tmp_path):
    (dav.root / "taken.flac").write_bytes(b"mine")
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "taken.flac"))
        up.add(UploadJob("2", str(tmp_path / "gone"), "2.flac"))
        wait_for(lambda: events.of("1", FAILED) and events.of("2", FAILED))
    finally:
        up.stop()
    assert (up.get("1").error, up.get("2").error) == (EXISTS, SOURCE)
    assert up.get("1").attempts == 1
    assert (dav.root / "taken.flac").read_bytes() == b"mine"


def test_server_errors_back_off_and_give_up_after_five(dav, song, tmp_path):
    dav.statuses = {"PUT": [503] * 5}
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: events.of("1", FAILED))
        job = up.get("1")
        assert (job.error, job.attempts) == (SERVER, 5)
        up.resume("1")
        wait_for(lambda: events.of("1", DONE))
    finally:
        up.stop()


def test_a_read_only_folder_fails_without_retries(dav, song, tmp_path):
    dav.read_only = True
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: events.of("1", FAILED))
    finally:
        up.stop()
    assert up.get("1").attempts == 1


def test_signed_out_blocks_the_queue_until_resume(dav, song, tmp_path):
    dav.auth = basic_auth("anna", "secret")
    send = folder(dav, "anna", "old")
    up, events = uploader(tmp_path, send)
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: up.blocked is not None)
        assert up.blocked.kind == AUTH
        assert up.get("1").state == QUEUED
        assert None in events.seen
        send._auth = basic_auth("anna", "secret")
        up.resume()
        wait_for(lambda: events.of("1", DONE))
    finally:
        up.stop()


def test_cancel_and_pause_stop_the_put_and_remove_the_part(dav, song,
                                                           tmp_path):
    dav.rate = 128 * 1024
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: any(j.done for j in events.of("1")))
        assert up.pause("1")
        wait_for(lambda: up._running is None)
        assert up.get("1").state == PAUSED
        up.add(UploadJob("2", str(song), "2.flac"))
        wait_for(lambda: any(j.done for j in events.of("2")))
        assert up.cancel("2")
        wait_for(lambda: up._running is None and "DELETE" in dav.methods())
        assert up.get("2") is None
    finally:
        up.stop()
    assert sorted(p.name for p in dav.root.iterdir()) == []
    assert "DELETE" in dav.methods()


def test_many_uploads_are_cancelled_with_one_write(dav, song, tmp_path,
                                                   monkeypatch):
    dav.rate = 128 * 1024
    up, events = uploader(tmp_path, folder(dav))
    try:
        up.add_many([UploadJob(str(n), str(song), f"{n}.flac")
                     for n in range(4)])
        wait_for(lambda: any(j.done for j in events.of("0")))
        writes = []
        save = up.queue.save
        with monkeypatch.context() as patch, up._wake:
            patch.setattr(up.queue, "save",
                          lambda: writes.append(1) or save())
            assert up.cancel_many(iter(["0", "2", "x", "3", "0"])) == \
                [True, True, False, True, False]
            assert len(writes) == 1
            assert [job.id for job in up.jobs()] == ["1"]
            assert up.cancel_many(["0", "x"]) == [False, False]
            assert len(writes) == 1
        dav.rate = 0
        wait_for(lambda: events.of("1", DONE))
    finally:
        up.stop()
    # The part of the running one is deleted. Not looked for on the disk:
    # this server may still write a body it had received by then.
    assert [path for method, path, _ in dav.requests
            if method == "DELETE"] == ["/dav/.0.flac.part"]
    assert [p.name for p in dav.root.glob("*.flac")] == ["1.flac"]


def test_many_uploads_are_paused_and_resumed_with_one_write(
        dav, song, tmp_path, monkeypatch):
    dav.rate = 128 * 1024
    up, events = uploader(tmp_path, folder(dav))
    writes = []
    save = up.queue.save
    try:
        up.add_many([UploadJob(str(n), str(song), f"{n}.flac")
                     for n in range(4)])
        wait_for(lambda: any(j.done for j in events.of("0")))
        with monkeypatch.context() as patch, up._wake:
            patch.setattr(up.queue, "save",
                          lambda: writes.append(1) or save())
            assert up.pause_many(iter(["0", "2", "x", "3", "0"])) == \
                [True, True, False, True, False]
            assert len(writes) == 1
            assert up.pause_many(["0", "x"]) == [False, False]
            assert len(writes) == 1
        dav.rate = 0
        wait_for(lambda: events.of("1", DONE))
        wait_for(lambda: up._running is None)
        assert [(job.id, job.state) for job in up.jobs()] == \
            [(name, PAUSED) for name in "023"]
        writes.clear()
        with monkeypatch.context() as patch, up._wake:
            patch.setattr(up.queue, "save",
                          lambda: writes.append(1) or save())
            up.resume_many(iter(["0", "x", "3", "0"]))
            assert len(writes) == 1
            up.resume_many([])
            assert len(writes) == 1
        wait_for(lambda: events.of("0", DONE) and events.of("3", DONE))
        assert [(job.id, job.state) for job in up.jobs()] == [("2", PAUSED)]
    finally:
        up.stop()
    assert sorted(p.name for p in dav.root.glob("*.flac")) == \
        ["0.flac", "1.flac", "3.flac"]


def test_resume_many_clears_blocked_unless_nothing_is_asked_for(
        dav, song, tmp_path):
    dav.auth = basic_auth("anna", "secret")
    send = folder(dav, "anna", "old")
    up, events = uploader(tmp_path, send)
    try:
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: up.blocked is not None)
        send._auth = basic_auth("anna", "secret")
        up.resume_many([])
        assert up.blocked.kind == AUTH
        up.resume_many(["1"])
        wait_for(lambda: events.of("1", DONE))
        assert up.blocked is None
    finally:
        up.stop()


def test_the_queue_survives_a_restart(dav, song, tmp_path):
    up, _ = uploader(tmp_path, folder(dav))
    up.set_allowed(False)
    up.add(UploadJob("1", str(song), "A/1.flac", len(DATA)))
    up.stop()
    again, events = uploader(tmp_path, folder(dav))
    try:
        assert again.get("1").source == str(song)
        wait_for(lambda: events.of("1", DONE))
    finally:
        again.stop()


def test_a_broken_entry_in_the_saved_queue_is_skipped(tmp_path):
    path = tmp_path / "uploads.json"
    path.write_text(json.dumps({"version": 1, "jobs": [
        {"id": "1", "source": 5, "target": "a"},
        {"id": "2", "source": "/x", "target": "b", "state": "running"}]}))
    queue = Queue(path, job_type=UploadJob)
    assert [(j.id, j.state) for j in queue.jobs()] == [("2", QUEUED)]


def test_a_part_that_cannot_be_removed_does_not_end_the_worker(
        dav, song, tmp_path, monkeypatch):
    """Recording how a job ended fails: that job fails, the next runs."""
    up, events = uploader(tmp_path, folder(dav))

    def fail(job):
        raise RuntimeError("no part")

    monkeypatch.setattr(up, "_remove_part", fail)
    upload = up._upload

    def paused(job, cancellable):
        if job.id == "1":
            up.pause("1")
        return upload(job, cancellable)

    monkeypatch.setattr(up, "_upload", paused)
    try:
        up.add_many([UploadJob("1", str(song), "A/1.flac"),
                     UploadJob("2", str(song), "A/2.flac")])
        wait_for(lambda: events.of("2", DONE))
        assert up.get("1").state == FAILED and up.get("1").error == "error"
    finally:
        up.stop()


def test_a_damaged_queue_file_does_not_end_the_worker(dav, song, tmp_path):
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "uploads.json").write_text(json.dumps({
        "version": 1, "jobs": [
            {"id": "1", "source": str(song), "target": "A/1.flac",
             "retry_at": "soon", "attempts": None}]}))
    up, events = uploader(tmp_path, folder(dav))
    try:
        wait_for(lambda: events.of("1", DONE))
    finally:
        up.stop()


def test_the_pause_a_server_asks_for_is_kept(song, tmp_path):
    def busy(*_args, **_kwargs):
        raise HttpError(SERVER, "Server error 503", 503,
                        headers={"Retry-After": "600"})
    up, events = uploader(tmp_path, busy)
    try:
        started = time.time()
        up.add(UploadJob("1", str(song), "1.flac"))
        wait_for(lambda: up.get("1").attempts == 1)
        assert 600 <= up.get("1").retry_at - started < 700
    finally:
        up.stop()
