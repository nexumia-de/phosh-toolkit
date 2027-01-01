"""downloads.Downloader end to end: real http.Client, real files, a file
server that misbehaves. What this does not prove: a real phone's
network changes and a real Navidrome or Jellyfin."""
import json
import threading
import time

import pytest
from gi.repository import Gio

from download_server import DownloadServer
from phosh_toolkit import download_fetch
from phosh_toolkit import download_storage as storage
from phosh_toolkit.download_fetch import SIZE, SPACE, part_path
from phosh_toolkit.download_queue import (DONE, FAILED, PAUSED, QUEUED,
                                          RUNNING, Queue)
from phosh_toolkit.downloads import TARGET, Downloader, Job
from phosh_toolkit.http import AUTH, NETWORK, SERVER, Client, HttpError
from phosh_toolkit.http_headers import Headers

DATA = bytes(range(256)) * 1024    # 256 KiB
OTHER = DATA[::-1]


@pytest.fixture
def files():
    s = DownloadServer({"/a": DATA, "/b": OTHER, "/c": DATA + OTHER}).start()
    yield s
    s.stop()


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

    def done(self, *ids):
        return all(self.of(i, DONE) for i in ids)


def wait_for(predicate, timeout=20):
    deadline = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < deadline, "condition not reached"
        time.sleep(0.01)


def settle(downloader):
    """Returns once every worker looked for work again and found none.
    Proves that nothing was started, which a fixed wait does not."""
    idle, take = set(), downloader._take

    def watched():
        job = take()
        if job is None:
            idle.add(threading.get_ident())
        return job
    downloader._take = watched
    try:
        with downloader._wake:
            downloader._wake.notify_all()
        wait_for(lambda: len(idle) == downloader.workers)
    finally:
        del downloader._take


def make(files, tmp_path, events=None, token=None, **kwargs):
    """A Downloader whose requests go through the app's client; the job
    id is the server path. Nothing waits long between attempts."""
    http = Client("Test/1.0 (+https://example.org)")
    credentials = {"token": token}

    def open_request(job, headers, cancellable=None):
        if credentials["token"]:
            headers = dict(headers, Authorization=credentials["token"])
        return http.open("GET", files.url + "/" + job.id, headers,
                         cancellable=cancellable)
    root = tmp_path / "offline"
    queue = Queue(root / "queue.json", backoff=lambda attempts: 0.05)
    downloader = Downloader(root, open_request, events, queue=queue,
                            reserve=0, **kwargs)
    downloader.credentials = credentials
    return downloader


@pytest.fixture
def events():
    return Events()


@pytest.fixture
def downloader(files, tmp_path, events):
    d = make(files, tmp_path, events, workers=2)
    yield d
    d.stop()


def run(downloader):
    downloader.start()
    downloader.set_allowed(True)


def test_downloads_the_queue_and_empties_it(downloader, events, files):
    assert downloader.add(Job("a", "songs/a.flac", size=len(DATA)))
    assert downloader.add(Job("b", "songs/b.flac"))
    assert not downloader.add(Job("a", "songs/again.flac"))
    run(downloader)
    wait_for(lambda: events.done("a", "b"))
    root = downloader.root
    assert (root / "songs" / "a.flac").read_bytes() == DATA
    assert (root / "songs" / "b.flac").read_bytes() == OTHER
    assert sorted(p.name for p in (root / "songs").iterdir()) == \
        ["a.flac", "b.flac"]
    assert downloader.jobs() == []
    assert Queue(root / "queue.json").jobs() == []
    done = events.of("a", DONE)[0]
    assert (done.done, done.total) == (len(DATA), len(DATA))
    assert events.of("a", RUNNING)
    assert downloader.used() >= 2 * len(DATA)


def test_many_downloads_are_queued_with_one_write(downloader, events, files,
                                                  monkeypatch):
    writes = []
    save = downloader.queue.save
    monkeypatch.setattr(downloader.queue, "save",
                        lambda: writes.append(1) or save())
    jobs = [Job(name, name) for name in "abc"]
    with pytest.raises(ValueError):
        downloader.add_many([*jobs, Job("x", "../x")])
    assert (downloader.jobs(), writes, events.seen) == ([], [], [])
    assert downloader.add_many(jobs[:2]) == [True, True]
    assert downloader.add_many(jobs) == [False, False, True]
    assert len(writes) == 2
    assert [(job.id, job.state) for job in events.seen] == \
        [("a", QUEUED), ("b", QUEUED), ("c", QUEUED)]
    run(downloader)
    wait_for(lambda: events.done("a", "b", "c"))


def test_a_job_that_is_gone_before_its_notify_is_not_told_as_none(
        files, tmp_path):
    seen = []

    def listener(job):
        seen.append(job)
        downloader.cancel("b")      # as a worker that finished it
    downloader = make(files, tmp_path, listener)
    assert downloader.add_many([Job("a", "a"), Job("b", "b")]) == \
        [True, True]
    assert [job and job.id for job in seen] == ["a"]


def test_nothing_runs_until_it_is_allowed(downloader, events, files):
    downloader.add(Job("a", "a"))
    downloader.start()
    settle(downloader)
    assert files.requests == [] and downloader.get("a").state == QUEUED
    downloader.set_allowed(True)
    wait_for(lambda: events.done("a"))
    assert None in events.seen


def test_losing_the_network_condition_stops_and_later_continues(
        downloader, events, files):
    files.rate = 100_000
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: any(j.done for j in events.of("a")))
    downloader.set_allowed(False)
    wait_for(lambda: downloader.get("a").state == QUEUED)
    job = downloader.get("a")
    assert job.attempts == 0     # not the download's fault
    have = part_path(downloader.root / "a").stat().st_size
    assert 0 < have < len(DATA)
    settle(downloader)
    assert len(files.requests) == 1
    files.rate = 0
    downloader.set_allowed(True)
    wait_for(lambda: events.done("a"))
    assert files.headers()["range"] == f"bytes={have}-"
    assert (downloader.root / "a").read_bytes() == DATA


def test_a_restart_continues_the_queue(files, tmp_path, events):
    files.rate = 100_000
    first = make(files, tmp_path, events)
    first.add(Job("a", "a"))
    first.add(Job("b", "b"))
    run(first)
    wait_for(lambda: any(j.done for j in events.of("a")))
    first.stop()
    assert part_path(first.root / "a").exists()
    files.rate = 0
    second = make(files, tmp_path, events)
    assert [(j.id, j.state) for j in second.jobs()] == \
        [("a", QUEUED), ("b", QUEUED)]
    run(second)
    try:
        wait_for(lambda: events.done("a", "b"))
    finally:
        second.stop()
    assert "range" in files.headers(1)
    assert (second.root / "a").read_bytes() == DATA
    assert (second.root / "b").read_bytes() == OTHER


def test_a_damaged_queue_file_does_not_end_the_worker(files, tmp_path,
                                                      events):
    """A time that is none, and one longer than a lock can wait."""
    (tmp_path / "offline").mkdir()
    (tmp_path / "offline" / "queue.json").write_text(json.dumps({
        "version": 1, "jobs": [
            {"id": "a", "target": "a", "retry_at": "soon"},
            {"id": "b", "target": "b", "retry_at": 1e300}]}))
    d = make(files, tmp_path, events)
    run(d)
    try:
        wait_for(lambda: events.done("a"))
        assert d.get("b").state == QUEUED
        time.sleep(0.1)     # the worker now waits for b
        d.resume("b")
        wait_for(lambda: events.done("b"))
    finally:
        d.stop()


def test_cancel_removes_the_job_and_its_part(downloader, events, files):
    files.rate = 100_000
    downloader.add(Job("a", "a"))
    downloader.add(Job("b", "b"))
    downloader.add(Job("c", "c"))    # waits: two workers
    run(downloader)
    wait_for(lambda: any(j.done for j in events.of("a")))
    assert downloader.cancel("a") and downloader.cancel("c")
    assert not downloader.cancel("a")
    files.rate = 0
    wait_for(lambda: events.done("b"))
    wait_for(lambda: sorted(p.name for p in downloader.root.iterdir()) ==
             ["b", "queue.json"])
    assert downloader.jobs() == []
    assert not events.done("a") and not events.done("c")


def test_many_downloads_are_cancelled_with_one_write(downloader, events,
                                                     files, monkeypatch):
    files.rate = 100_000
    files.files.update({"/d": DATA, "/e": OTHER})
    downloader.add_many([Job(name, name) for name in "abcde"])
    # A part from an earlier attempt of a job that waits.
    part_path(downloader.root / "d").write_bytes(DATA[:100])
    run(downloader)     # two workers: a and b run, the others wait
    wait_for(lambda: all(any(j.done for j in events.of(n)) for n in "ab"))
    writes = []
    with monkeypatch.context() as patch:
        save = downloader.queue.save
        patch.setattr(downloader.queue, "save",
                      lambda: writes.append(1) or save())
        with downloader._wake:      # no write of a worker in between
            assert downloader.cancel_many(iter(["a", "c", "x", "d", "a"])) \
                == [True, True, False, True, False]
            assert len(writes) == 1
            assert [job.id for job in downloader.jobs()] == ["b", "e"]
            assert not part_path(downloader.root / "d").exists()
            assert downloader.cancel_many(["a", "x"]) == [False, False]
            assert downloader.cancel_many([]) == []
            assert len(writes) == 1
    files.rate = 0
    wait_for(lambda: events.done("b", "e"))
    wait_for(lambda: sorted(p.name for p in downloader.root.iterdir()) ==
             ["b", "e", "queue.json"])
    assert not any(events.done(name) for name in "acd")


def test_a_cancelled_id_can_be_queued_again(downloader, events, files):
    files.rate = 100_000
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: any(j.done for j in events.of("a")))
    downloader.cancel("a")
    files.rate = 0
    assert downloader.add(Job("a", "a"))
    wait_for(lambda: events.done("a"))
    assert (downloader.root / "a").read_bytes() == DATA
    assert not part_path(downloader.root / "a").exists()


def test_cancel_all_leaves_finished_files(downloader, events, files):
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: events.done("a"))
    files.rate = 50_000
    downloader.add(Job("b", "b"))
    downloader.add(Job("c", "c"))
    wait_for(lambda: any(j.done for j in events.of("b")))
    downloader.cancel_all()
    wait_for(lambda: sorted(p.name for p in downloader.root.iterdir()) ==
             ["a", "queue.json"])
    assert downloader.jobs() == []
    assert storage.remove_all(downloader.root) >= len(DATA)


def test_pause_keeps_the_part_and_resume_continues(downloader, events,
                                                   files):
    files.rate = 100_000
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: any(j.done for j in events.of("a")))
    assert downloader.pause("a")
    wait_for(lambda: len(events.of("a", PAUSED)) >= 2)   # worker let go
    have = part_path(downloader.root / "a").stat().st_size
    settle(downloader)
    assert downloader.get("a").state == PAUSED and len(files.requests) == 1
    files.rate = 0
    downloader.resume("a")
    wait_for(lambda: events.done("a"))
    assert files.headers()["range"] == f"bytes={have}-"
    assert (downloader.root / "a").read_bytes() == DATA


def test_many_downloads_are_paused_and_resumed_with_one_write(
        downloader, events, files, monkeypatch):
    files.rate = 100_000
    files.files["/d"] = DATA
    downloader.add_many([Job(name, name) for name in "abcd"])
    run(downloader)     # two workers: a and b run, the others wait
    wait_for(lambda: all(any(j.done for j in events.of(n)) for n in "ab"))
    writes = []
    save = downloader.queue.save
    with monkeypatch.context() as patch:
        patch.setattr(downloader.queue, "save",
                      lambda: writes.append(1) or save())
        with downloader._wake:      # no write of a worker in between
            assert downloader.pause_many(iter(["a", "c", "x", "b", "a"])) \
                == [True, True, False, True, False]
            assert len(writes) == 1
            for name in "abc":
                assert len(events.of(name, PAUSED)) == 1
            assert downloader.pause_many(["a", "x"]) == [False, False]
            assert downloader.pause_many([]) == []
            assert len(writes) == 1
    files.rate = 0
    wait_for(lambda: events.done("d"))
    wait_for(lambda: not downloader._running)
    assert [(job.id, job.state) for job in downloader.jobs()] == \
        [(name, PAUSED) for name in "abc"]
    have = part_path(downloader.root / "a").stat().st_size
    assert 0 < have < len(DATA)
    files.requests.clear()
    writes.clear()
    with monkeypatch.context() as patch:
        patch.setattr(downloader.queue, "save",
                      lambda: writes.append(1) or save())
        with downloader._wake:
            downloader.resume_many(iter(["a", "x", "c", "a"]))
            assert len(writes) == 1
            assert [len(events.of(name, QUEUED)) for name in "abc"] == \
                [2, 1, 2]       # the first when it was added
    wait_for(lambda: events.done("a", "c"))
    # a went on where it was; b was not asked for and stays.
    assert [files.headers(n)["range"] for n, request
            in enumerate(files.requests) if request[1] == "/a"] == \
        [f"bytes={have}-"]
    assert (downloader.root / "a").read_bytes() == DATA
    assert [(job.id, job.state) for job in downloader.jobs()] == \
        [("b", PAUSED)]


def test_resume_many_clears_blocked_unless_nothing_is_asked_for(
        files, tmp_path, events):
    files.token = "Bearer good"
    downloader = make(files, tmp_path, events, token="Bearer old")
    downloader.add_many([Job("a", "a"), Job("b", "b")])
    run(downloader)
    try:
        wait_for(lambda: downloader.blocked is not None)
        downloader.pause("a")
        downloader.credentials["token"] = "Bearer good"
        downloader.resume_many([])
        assert downloader.blocked.kind == AUTH
        events.seen.clear()
        downloader.resume_many(["a"])
        assert downloader.blocked is None and None in events.seen
        wait_for(lambda: events.done("a", "b"))
    finally:
        downloader.stop()


@pytest.mark.parametrize("change, state", [
    (lambda d: d.pause_many(["a", "b"]), PAUSED),
    (lambda d: d.resume_many(["a", "b"]), QUEUED),
    (lambda d: d.resume(), QUEUED)],
    ids=["pause_many", "resume_many", "resume"])
def test_a_job_that_is_gone_before_its_notify_is_not_told_any_more(
        files, tmp_path, change, state):
    seen = []

    def listener(job):
        seen.append(job and (job.id, job.state))
        downloader.cancel("b")      # as a worker that finished it
    downloader = make(files, tmp_path)
    downloader.add_many([Job("a", "a"), Job("b", "b")])
    if state == QUEUED:
        for name in "ab":
            downloader.pause(name)
    downloader.notify = listener
    change(downloader)
    assert seen == [("a", state)]


def test_signed_out_blocks_the_queue_until_resume(files, tmp_path, events):
    files.token = "Bearer good"
    downloader = make(files, tmp_path, events, token="Bearer old")
    downloader.add(Job("a", "a"))
    downloader.add(Job("b", "b"))
    run(downloader)
    try:
        wait_for(lambda: downloader.blocked is not None)
        assert isinstance(downloader.blocked, HttpError)
        assert downloader.blocked.kind == AUTH
        settle(downloader)
        # One request told it; the others are not sent to be refused.
        assert len(files.requests) == 1
        assert [(j.state, j.attempts) for j in downloader.jobs()] == \
            [(QUEUED, 0), (QUEUED, 0)]
        downloader.credentials["token"] = "Bearer good"
        downloader.resume()
        wait_for(lambda: events.done("a", "b"))
        assert downloader.blocked is None
    finally:
        downloader.stop()


def test_a_refusal_from_before_the_sign_in_does_not_block_again(
        files, tmp_path, events):
    files.token = "Bearer good"
    downloader = make(files, tmp_path, events, token="Bearer old", workers=2)
    refused, report = threading.Event(), threading.Event()
    send = downloader.open_request

    def open_request(job, headers, cancellable=None):
        try:
            return send(job, headers)
        finally:
            if job.id == "b" and not refused.is_set():
                refused.set()
                report.wait(20)
    downloader.open_request = open_request
    downloader.add(Job("b", "b"))
    run(downloader)
    try:
        wait_for(refused.is_set)
        downloader.add(Job("a", "a"))
        wait_for(lambda: downloader.blocked is not None)
        downloader.credentials["token"] = "Bearer good"
        downloader.resume()
        report.set()
        wait_for(lambda: events.done("a", "b"), 5)
        assert downloader.blocked is None
    finally:
        report.set()
        downloader.stop()


def test_a_server_error_is_tried_again_a_missing_file_is_not(
        downloader, events, files):
    files.statuses = [503, 502]
    downloader.add(Job("a", "a"))
    downloader.add(Job("missing", "m"))
    run(downloader)
    wait_for(lambda: events.done("a"))
    wait_for(lambda: events.of("missing", FAILED))
    failed = downloader.get("missing")
    assert failed.error == SERVER and "404" in failed.message
    settle(downloader)
    asked = [path for _method, path, _headers in files.requests]
    # The two 5xx went to whichever job asked first; each was followed
    # by another attempt, the 404 by none.
    assert len(asked) == 4
    assert asked.count("/missing") == failed.attempts < 4
    files.files["/missing"] = DATA
    downloader.resume("missing")
    wait_for(lambda: events.done("missing"))


def test_it_gives_up_after_the_last_attempt(downloader, events, files):
    downloader.add(Job("a", "a", size=len(DATA) + 1))   # never matches
    run(downloader)
    wait_for(lambda: events.of("a", FAILED))
    job = downloader.get("a")
    assert (job.error, job.attempts) == (SIZE, 5)
    assert sorted(p.name for p in downloader.root.iterdir()) == \
        ["queue.json"]


def test_attempts_that_continue_the_part_do_not_use_up_the_tries(
        downloader, events, files):
    files.break_after = [20_000] * 8    # more breaks than MAX_ATTEMPTS
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: events.done("a") or events.of("a", FAILED))
    assert events.done("a") and not events.of("a", FAILED)
    assert (downloader.root / "a").read_bytes() == DATA
    assert max(job.attempts for job in events.of("a")) == 1


def test_attempts_that_get_nowhere_still_give_up(downloader, events, files):
    files.ranges = False    # every attempt starts again at the same point
    files.break_after = [20_000] * 20
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: events.of("a", FAILED))
    job = downloader.get("a")
    # The first attempt made progress and began the count at 1, the
    # next four did not.
    assert (job.error, job.attempts) == (NETWORK, 5)
    assert len(files.requests) == 5


def test_a_restart_that_gets_less_far_than_before_is_no_progress(
        downloader, events, files):
    files.ranges = False    # every attempt starts the part again
    # Every second attempt gets further than the one before it, never
    # as far as the first.
    files.break_after = [40_000, 10_000, 20_000, 12_000, 22_000, 14_000,
                         24_000, 16_000, 26_000, 18_000]
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: events.of("a", FAILED))
    job = downloader.get("a")
    assert (job.error, job.attempts) == (NETWORK, 5)
    assert len(files.requests) == 5


def test_the_space_limit_stops_a_download_before_it_starts(
        files, tmp_path, events):
    downloader = make(files, tmp_path, events, limit=len(DATA) + 50_000)
    downloader.add(Job("a", "a", size=len(DATA)))
    downloader.add(Job("b", "b", size=len(OTHER)))
    downloader.add(Job("c", "c", estimate=2 * len(DATA)))
    run(downloader)
    try:
        wait_for(lambda: events.done("a"))
        wait_for(lambda: events.of("b", FAILED) and events.of("c", FAILED))
        b = downloader.get("b")
        assert b.error == SPACE and b.attempts == 1
        assert 0 < b.missing <= len(OTHER)
        asked = [path for _method, path, _headers in files.requests]
        assert asked == ["/a"]
        downloader.limit = None
        downloader.resume()
        wait_for(lambda: events.done("b", "c"))
    finally:
        downloader.stop()



@pytest.mark.parametrize("second", [
    {"size": len(OTHER)}, {"estimate": len(OTHER)}])
def test_two_workers_share_the_space_limit(files, tmp_path, events, second):
    # Both start at once; before #129 both saw the same free budget and
    # together wrote past the limit.
    files.rate = 2 * 1024 * 1024
    limit = len(DATA) + 50_000
    downloader = make(files, tmp_path, events, workers=2, limit=limit)
    downloader.add(Job("a", "a", size=len(DATA)))
    downloader.add(Job("b", "b", **second))
    run(downloader)
    try:
        wait_for(lambda: all(events.of(i, DONE) or events.of(i, FAILED)
                             for i in "ab"), timeout=30)
        assert downloader.used() <= limit
        done = [i for i in "ab" if events.of(i, DONE)]
        assert len(done) == 1
        failed = downloader.get("b" if done == ["a"] else "a")
        assert failed.error == SPACE and failed.missing > 0
    finally:
        downloader.stop()


@pytest.mark.parametrize("second", [
    {"size": len(DATA)}, {"estimate": len(DATA)}, {}])
def test_bytes_counted_twice_do_not_end_a_running_download(
        files, tmp_path, events, second):
    # A slow count while the first job writes: what its part grew then is
    # in used() and in the growth since. Before #239 the second job was
    # refused and the first one too, although it fits alone.
    files.rate = 2 * 1024 * 1024
    limit = len(DATA) + 50_000
    counts = []

    def used():
        counts.append(1)
        if len(counts) == 2:
            wait_for(lambda: any(part_path(downloader.root / i).exists()
                                 for i in "ab"))
            time.sleep(0.06)
        return storage.used(downloader.root)
    downloader = make(files, tmp_path, events, workers=2, limit=limit,
                      used=used)
    downloader.add(Job("a", "a", size=len(DATA)))
    downloader.add(Job("b", "b", **second))
    run(downloader)
    try:
        wait_for(lambda: all(events.of(i, DONE) or events.of(i, FAILED)
                             for i in "ab"), timeout=30)
        assert storage.used(downloader.root) <= limit
        done = [i for i in "ab" if events.of(i, DONE)]
        assert len(done) == 1
        assert downloader.get("b" if done == ["a"] else "a").error == SPACE
    finally:
        downloader.stop()


@pytest.mark.parametrize("external", [False, True])
def test_a_job_that_starts_while_another_is_published_fits(
        files, tmp_path, events, monkeypatch, external):
    # The first file has its name, but its worker still syncs the folder:
    # its bytes and what its job expected were both counted (#250).
    downloader = make(files, tmp_path, events, workers=2, external=external,
                      limit=2 * len(DATA) + 50_000)
    downloader.root.mkdir(parents=True, exist_ok=True)
    sync, started = download_fetch.sync_directory, []

    def slow_sync(directory):
        if not started:
            started.append(1)
            assert (downloader.root / "a").exists()
            downloader.add(Job("b", "b", size=len(DATA)))
            wait_for(lambda: events.of("b", FAILED) or
                     part_path(downloader.root / "b").exists() or
                     (downloader.root / "b").exists())
        sync(directory)
    monkeypatch.setattr(download_fetch, "sync_directory", slow_sync)
    downloader.add(Job("a", "a", size=len(DATA)))
    run(downloader)
    try:
        wait_for(lambda: events.done("a", "b") or events.of("b", FAILED))
        assert events.done("a", "b")
    finally:
        downloader.stop()


def test_used_may_ask_the_engine_while_another_worker_finishes(
        files, tmp_path, events):
    # Nauta's used() reads jobs() for a folder of the user. In v0.15.0 one
    # worker held the budget's lock and waited for the engine's in
    # used(), the other held the engine's and waited in release().
    counts, counting = [], threading.Event()

    def used():
        counts.append(1)
        if len(counts) == 2:
            # The first job may end now, while the second is counted.
            counting.set()
            wait_for(lambda: any((downloader.root / i).exists() for i in "ab"))
            time.sleep(0.2)     # its worker gets to release()
        downloader.jobs()
        return storage.used(downloader.root)
    downloader = make(files, tmp_path, events, workers=2, limit=10 ** 9,
                      used=used)
    send = downloader.open_request

    def open_request(job, headers, cancellable=None):
        counting.wait(5)
        return send(job, headers, cancellable)
    downloader.open_request = open_request
    downloader.add(Job("a", "a"))
    downloader.add(Job("b", "b"))
    run(downloader)
    # Not in a `finally`: stop() would wait for the engine's lock for ever.
    wait_for(lambda: events.done("a", "b"), timeout=5)
    downloader.stop()


def test_a_file_that_is_already_there_needs_no_request(downloader, events,
                                                       files):
    downloader.root.mkdir(parents=True)
    (downloader.root / "a").write_bytes(DATA)
    downloader.add(Job("a", "a", size=len(DATA)))
    run(downloader)
    wait_for(lambda: events.done("a"))
    assert files.requests == []


def test_the_own_root_takes_a_file_of_the_size_as_done(downloader, events,
                                                       files):
    downloader.root.mkdir(parents=True)
    (downloader.root / "a").write_bytes(b"z" * len(DATA))
    downloader.add(Job("a", "a", size=len(DATA)))
    run(downloader)
    wait_for(lambda: events.done("a"))
    assert files.requests == []


def test_a_target_outside_the_directory_is_refused(downloader, events,
                                                   files, tmp_path):
    with pytest.raises(ValueError):
        downloader.add(Job("a", "../outside"))
    assert downloader.jobs() == []
    # Also one that got into the queue file another way.
    downloader.queue.add(Job("a", "../outside"))
    run(downloader)
    wait_for(lambda: events.of("a", FAILED))
    assert downloader.get("a").error == TARGET
    assert not (tmp_path / "outside").exists() and files.requests == []


def test_a_failing_listener_or_request_does_not_end_the_workers(
        files, tmp_path):
    seen = []

    def listener(job):
        seen.append(job)
        raise RuntimeError("listener bug")
    downloader = make(files, tmp_path, listener)

    def broken(job, headers):
        raise RuntimeError("app bug")
    good, downloader.open_request = downloader.open_request, broken
    downloader.add(Job("a", "a"))
    run(downloader)
    try:
        wait_for(lambda: any(j is not None and j.state == FAILED
                             for j in seen))
        assert downloader.get("a").error == "error"
        downloader.open_request = good
        downloader.add(Job("b", "b"))
        wait_for(lambda: any(j is not None and j.state == DONE
                             for j in seen))
    finally:
        downloader.stop()


def test_stop_ends_the_threads(downloader, files):
    files.rate = 50_000
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: len(files.requests) == 1)
    threads = list(downloader._threads)
    downloader.stop()
    assert not any(t.is_alive() for t in threads)
    assert downloader.get("a").state == QUEUED


def test_stop_ends_a_request_that_waits_for_its_headers(
        files, tmp_path, events):
    files.hold = threading.Event()
    d = make(files, tmp_path, events)
    d.add(Job("a", "a"))
    try:
        run(d)
        wait_for(lambda: files.requests)
        threads = list(d._threads)
        started = time.monotonic()
        d.stop(timeout=5)
        assert not any(t.is_alive() for t in threads)
        assert time.monotonic() - started < 5
        assert d.get("a").state == QUEUED
    finally:
        files.hold.set()
        d.stop()


def test_turning_the_network_off_ends_a_request_that_waits(
        files, tmp_path, events):
    files.hold = threading.Event()
    d = make(files, tmp_path, events)
    d.add(Job("a", "a"))
    try:
        run(d)
        wait_for(lambda: files.requests)
        d.set_allowed(False)
        wait_for(lambda: d.get("a").state == QUEUED, timeout=5)
    finally:
        files.hold.set()
        d.stop()


def test_a_worker_that_outlived_stop_ends_after_the_next_start(
        files, tmp_path, events):
    # An app's open_request that does not pass the cancellable on stays
    # in the request, so a worker can still be in it when stop() gives
    # up waiting.
    gate = threading.Event()
    d = make(files, tmp_path, events)
    opened = d.open_request

    def slow(job, headers):
        gate.wait(20)
        return opened(job, headers)
    d.open_request = slow
    d.add(Job("a", "a"))
    try:
        run(d)
        wait_for(lambda: events.of("a", RUNNING))
        old = list(d._threads)
        d.stop(timeout=0.05)
        assert old[0].is_alive()
        d.start()
        gate.set()
        wait_for(lambda: events.done("a"))
        wait_for(lambda: not old[0].is_alive(), timeout=5)
        assert (tmp_path / "offline" / "a").read_bytes() == DATA
    finally:
        gate.set()
        d.stop()


def test_a_pause_stays_when_the_request_then_fails(files, tmp_path, events):
    # Paused while the request was still open: its failure must not
    # queue the job again behind the user's back.
    gate = threading.Event()
    d = make(files, tmp_path, events)

    def failing(job, headers):
        gate.wait(20)
        raise HttpError(NETWORK, "Connection lost")
    d.open_request = failing
    d.add(Job("a", "a"))
    try:
        run(d)
        wait_for(lambda: events.of("a", RUNNING))
        assert d.pause("a")
        gate.set()
        wait_for(lambda: not d._running)
        job = d.get("a")
        assert (job.state, job.attempts, job.error) == (PAUSED, 0, "")
    finally:
        gate.set()
        d.stop()


def test_the_room_check_ignores_a_removed_part(files, tmp_path, events):
    # The last attempt counted its bytes in `done`, then its part was
    # removed (wrong length): they are no longer on disk.
    downloader = make(files, tmp_path, events, limit=len(DATA) + 10_000)
    downloader.add(Job("a", "a", size=len(DATA)))
    downloader.queue.get("a").done = len(DATA)
    run(downloader)
    try:
        wait_for(lambda: events.done("a") or events.of("a", FAILED))
        assert events.done("a")
    finally:
        downloader.stop()


def test_a_file_that_is_there_loses_old_part_files(downloader, events,
                                                   files):
    downloader.root.mkdir(parents=True)
    (downloader.root / "a").write_bytes(DATA)
    part_path(downloader.root / "a").write_bytes(DATA[:10])
    (downloader.root / ".a.part.json").write_text("{}")
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: events.done("a"))
    assert sorted(p.name for p in downloader.root.iterdir()) == \
        ["a", "queue.json"]


@pytest.mark.parametrize("resumable", [True, False])
def test_a_restart_does_not_count_the_old_part(files, tmp_path, events,
                                               resumable):
    # The old part is removed (a live conversion always starts again; a
    # server without ranges answers 200), so it takes no room.
    files.ranges = False
    downloader = make(files, tmp_path, events, limit=len(DATA) + 10_000)
    downloader.root.mkdir(parents=True)
    part_path(downloader.root / "a").write_bytes(DATA[:len(DATA) // 2])
    downloader.add(Job("a", "a", size=len(DATA), resumable=resumable))
    run(downloader)
    try:
        wait_for(lambda: events.done("a") or events.of("a", FAILED))
        assert events.done("a")
        assert (downloader.root / "a").read_bytes() == DATA
    finally:
        downloader.stop()


def test_the_pause_a_server_asks_for_is_kept(downloader):
    downloader.open_request = lambda *_args, **_kwargs: (
        429, Headers([("retry-after", "600")]), Gio.MemoryInputStream())
    started = time.time()
    downloader.add(Job("a", "a"))
    run(downloader)
    wait_for(lambda: downloader.get("a").attempts == 1)
    assert 600 <= downloader.get("a").retry_at - started < 700
