"""The saved download queue, the room accounting and the network
condition: pure code, no server."""
import errno
import json
import os
import stat

import pytest

from phosh_toolkit import download_network as network
from phosh_toolkit import download_storage as storage
from phosh_toolkit.download_queue import (FAILED, MAX_ATTEMPTS, PAUSED,
                                          QUEUED, RUNNING, Job, Queue,
                                          backoff)
from phosh_toolkit.route import LOCAL, REMOTE


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def queue(tmp_path, clock):
    return Queue(tmp_path / "queue.json", clock, spread=lambda s: s)


def test_backoff_grows_and_is_capped():
    assert [backoff(n) for n in (1, 2, 3, 4)] == [30, 60, 120, 240]
    assert backoff(40) == 3600


def test_jobs_run_in_the_order_added_and_only_once(queue):
    assert queue.add(Job("a", "songs/a"))
    assert queue.add(Job("b", "songs/b", size=5))
    assert not queue.add(Job("a", "songs/other"))
    assert len(queue) == 2 and "a" in queue
    assert queue.next().id == "a"
    assert queue.next(skip={"a"}).id == "b"
    queue.start("a")
    assert queue.next().id == "b"
    assert queue.get("a").target == "songs/a"


def test_many_jobs_are_added_with_one_write(queue, tmp_path, clock,
                                            monkeypatch):
    queue.add(Job("b", "songs/b"))
    queue.fail("b", "server", "Server error 404", retry=False)
    writes = []
    save = queue.save
    monkeypatch.setattr(queue, "save", lambda: writes.append(1) or save())
    jobs = [Job("a", "songs/a", state=FAILED, attempts=3, error="x"),
            Job("b", "songs/other"), Job("c", "songs/c"),
            Job("a", "songs/again")]
    assert queue.add_many(iter(jobs)) == [True, False, True, False]
    assert len(writes) == 1
    # One that was queued already stays as it is, a new one starts clean.
    b, a, c = Queue(tmp_path / "queue.json", clock).jobs()
    assert (b.id, b.target, b.state) == ("b", "songs/b", FAILED)
    assert (a.id, a.target, a.state) == ("a", "songs/a", QUEUED)
    assert (a.attempts, a.error, c.id) == (0, "", "c")
    # Nothing new, nothing written.
    assert queue.add_many(jobs) == [False] * 4
    assert queue.add_many([]) == []
    assert len(writes) == 1


def test_many_jobs_are_removed_with_one_write(queue, tmp_path, clock,
                                              monkeypatch):
    queue.add_many([Job(name, f"songs/{name}") for name in "abcd"])
    writes = []
    save = queue.save
    monkeypatch.setattr(queue, "save", lambda: writes.append(1) or save())
    removed = queue.remove_many(iter(["c", "x", "a", "c"]))
    assert [job and job.target for job in removed] == \
        ["songs/c", None, "songs/a", None]
    assert len(writes) == 1
    assert [job.id for job in Queue(tmp_path / "queue.json", clock).jobs()] \
        == ["b", "d"]
    # Nothing removed, nothing written.
    assert queue.remove_many(["a", "x"]) == [None, None]
    assert queue.remove_many([]) == []
    assert len(writes) == 1


def test_ids_that_fail_half_way_remove_nothing(queue, tmp_path, clock):
    queue.add_many([Job(name, f"songs/{name}") for name in "ab"])

    def ids():
        yield "a"
        raise AttributeError("the app's own mistake")

    with pytest.raises(AttributeError):
        queue.remove_many(ids())
    for same in (queue, Queue(tmp_path / "queue.json", clock)):
        assert [job.id for job in same.jobs()] == ["a", "b"]


def test_many_jobs_are_paused_and_retried_with_one_write(
        queue, tmp_path, clock, monkeypatch):
    queue.add_many([Job(name, f"songs/{name}") for name in "abcdef"])
    queue.start("a")
    queue.start("b")
    queue.fail("c", "server", "Server error 404", retry=False)
    queue.fail("d", "network", "No connection")
    writes = []
    save = queue.save
    monkeypatch.setattr(queue, "save", lambda: writes.append(1) or save())

    def states():
        saved = Queue(tmp_path / "queue.json", clock).jobs()
        # A saved running job is read as queued.
        assert [job.state for job in saved] == \
            [QUEUED if job.state == RUNNING else job.state
             for job in queue.jobs()]
        return [job.state for job in queue.jobs()]

    # Running, queued, waiting after a failure: held. Failed, unknown, a
    # second time: not.
    assert queue.pause_many(iter(["a", "e", "c", "x", "d", "a"])) == \
        [True, True, False, False, True, False]
    assert len(writes) == 1
    assert states() == [PAUSED, RUNNING, FAILED, PAUSED, PAUSED, QUEUED]
    # Nothing paused, nothing written.
    assert queue.pause_many(["a", "x"]) == [False, False]
    assert queue.pause_many([]) == []
    assert len(writes) == 1

    changed = queue.retry_many(iter(["e", "b", "c", "x", "d", "f", "e"]))
    assert [job.id for job in changed] == ["e", "c", "d"]
    assert len(writes) == 2
    assert states() == [PAUSED, RUNNING, QUEUED, QUEUED, QUEUED, QUEUED]
    for job in changed:
        assert (job.attempts, job.retry_at, job.error, job.message) == \
            (0, 0, "", "")
    # Nothing changed, nothing written.
    assert queue.retry_many(["b", "e", "x"]) == []
    assert queue.retry_many([]) == []
    assert len(writes) == 2


def test_ids_that_fail_half_way_pause_and_retry_nothing(queue):
    queue.add_many([Job(name, f"songs/{name}") for name in "ab"])
    queue.pause("b")

    def ids():
        yield from "ab"
        raise AttributeError("the app's own mistake")

    for change in (queue.pause_many, queue.retry_many):
        with pytest.raises(AttributeError):
            change(ids())
        assert [job.state for job in queue.jobs()] == [QUEUED, PAUSED]


def test_the_queue_survives_a_restart(queue, tmp_path, clock):
    queue.add(Job("a", "songs/a", size=10, estimate=12, resumable=False))
    queue.add(Job("b", "songs/b"))
    queue.add(Job("c", "songs/c"))
    queue.start("a").done = 7
    queue.pause("b")
    queue.fail("c", "server", "Server error 404", retry=False)
    again = Queue(tmp_path / "queue.json", clock)
    a, b, c = again.jobs()
    # A download that ran when the app closed is in line again; its
    # progress is what the part file holds, not a saved number.
    assert (a.state, a.done, a.size, a.estimate, a.resumable) == \
        (QUEUED, 0, 10, 12, False)
    assert b.state == PAUSED
    assert (c.state, c.error, c.message) == (FAILED, "server",
                                             "Server error 404")
    mode = stat.S_IMODE(os.stat(tmp_path / "queue.json").st_mode)
    assert mode == 0o600
    assert "done" not in json.loads(
        (tmp_path / "queue.json").read_text())["jobs"][0]
    assert not (tmp_path / "queue.tmp").exists()


def test_a_failure_waits_longer_each_time_then_gives_up(queue, clock):
    queue.add(Job("a", "songs/a"))
    for attempt in range(1, MAX_ATTEMPTS):
        queue.start("a")
        job = queue.fail("a", "network", "No route")
        assert job.state == QUEUED
        assert job.retry_at == clock.now + backoff(attempt)
        assert queue.next() is None
        assert queue.wait() == backoff(attempt)
        clock.now = job.retry_at
        assert queue.next() is job
    queue.start("a")
    assert queue.fail("a", "network", "No route").state == FAILED
    assert queue.next() is None and queue.wait() is None
    queue.retry("a")
    job = queue.get("a")
    assert (job.state, job.attempts, job.error) == (QUEUED, 0, "")
    assert queue.next() is job


@pytest.mark.parametrize("after, pause", [
    (0, 30), (10, 30), (120, 120), (10 ** 9, 3600), (float("inf"), 3600)])
def test_the_server_can_ask_for_a_longer_pause(queue, clock, after, pause):
    queue.add(Job("a", "songs/a"))
    queue.start("a")
    queue.fail("a", "server", "Server error 503", after=after)
    assert queue.wait() == pause


def test_pauses_are_spread_but_never_shorter(tmp_path, clock):
    queue = Queue(tmp_path / "queue.json", clock)
    jobs = [Job(str(n), f"songs/{n}") for n in range(50)]
    queue.add_many(jobs)
    pauses = {queue.fail(job.id, "server", "x", after=100).retry_at
              - clock.now for job in jobs}
    assert len(pauses) > 1
    assert 100 <= min(pauses) and max(pauses) <= 110


def test_a_failure_without_retry_is_final_at_once(queue):
    queue.add(Job("a", "songs/a"))
    job = queue.fail("a", "space", "Not enough space", retry=False,
                     missing=500)
    assert (job.state, job.missing, job.attempts) == (FAILED, 500, 1)
    assert queue.fail("gone", "network", "x") is None


def test_an_attempt_that_progressed_starts_the_count_again(queue, clock):
    queue.add(Job("a", "songs/a"))
    for _ in range(MAX_ATTEMPTS - 1):
        queue.start("a")
        queue.fail("a", "network", "No route")
    assert queue.get("a").attempts == MAX_ATTEMPTS - 1
    queue.start("a")
    job = queue.fail("a", "network", "No route", progressed=True)
    assert (job.state, job.attempts) == (QUEUED, 1)
    assert job.retry_at == clock.now + backoff(1)


def test_requeue_does_not_count_as_failure(queue):
    queue.add(Job("a", "songs/a"))
    queue.start("a")
    queue.requeue("a")
    job = queue.get("a")
    assert (job.state, job.attempts, job.retry_at) == (QUEUED, 0, 0)


def test_pause_retry_remove_and_clear(queue):
    for name in "abc":
        queue.add(Job(name, f"songs/{name}"))
    queue.start("a")
    assert queue.pause("a") and queue.pause("b")
    assert not queue.pause("b") and not queue.pause("gone")
    assert queue.next().id == "c"
    assert [job.id for job in queue.retry()] == ["a", "b"]
    assert queue.get("a").state == QUEUED
    assert queue.remove("b").id == "b" and queue.remove("b") is None
    assert [job.id for job in queue.clear()] == ["a", "c"]
    assert len(queue) == 0


def test_retry_leaves_a_running_job_alone(queue):
    queue.add(Job("a", "songs/a"))
    queue.start("a")
    assert queue.retry() == []
    assert queue.get("a").state == RUNNING


def test_a_broken_queue_file_is_kept_and_replaced(tmp_path, clock):
    path = tmp_path / "queue.json"
    path.write_text("{ not json")
    queue = Queue(path, clock)
    assert len(queue) == 0
    assert (tmp_path / "queue.bad").read_text() == "{ not json"
    path.write_text(json.dumps({"version": 1, "jobs": [
        {"id": "a", "target": "songs/a", "unknown": 1}, {"id": "b"}, 5]}))
    assert [job.id for job in Queue(path, clock).jobs()] == ["a"]
    path.write_text(json.dumps({"version": 99, "jobs": [{"id": "a"}]}))
    assert Queue(path, clock).jobs() == []


def test_file_names_never_come_from_server_data():
    name = storage.file_name("../../etc/passwd", "flac")
    assert len(name) == 64 + 5 and name.endswith(".flac")
    assert "/" not in name and ".." not in name
    assert storage.file_name("a", ".MP3").endswith(".mp3")
    assert "." not in storage.file_name("a", "x/../y")
    assert "." not in storage.file_name("a")
    assert storage.file_name("a") != storage.file_name("b")
    assert storage.file_name(7) == storage.file_name("7")


def test_targets_stay_below_the_downloads_directory(tmp_path):
    root = tmp_path / "offline"
    root.mkdir()
    assert storage.resolve(root, "songs/a.flac") == root / "songs" / "a.flac"
    for bad in ("../a", "songs/../../a", "/etc/passwd", "", "."):
        with pytest.raises(ValueError):
            storage.resolve(root, bad)
    (root / "link").symlink_to(tmp_path)
    with pytest.raises(ValueError):
        storage.resolve(root, "link/a")


def test_used_counts_files_and_parts_but_follows_no_links(tmp_path):
    root = tmp_path / "offline"
    assert storage.used(root) == 0
    (root / "songs").mkdir(parents=True)
    (root / "songs" / "a.flac").write_bytes(b"x" * 1000)
    (root / "songs" / "b.flac.part").write_bytes(b"x" * 300)
    big = tmp_path / "big"
    big.write_bytes(b"x" * 5000)
    (root / "link").symlink_to(big)
    assert 1300 <= storage.used(root) < 1300 + 200
    assert storage.free(root / "not" / "yet" / "there") > 0
    assert storage.remove_all(root) >= 1300
    assert not root.exists() and big.exists()


def test_room_respects_the_limit_and_the_reserve():
    gb = 1000 ** 3
    assert storage.room(0, 10 * gb) == 10 * gb - storage.RESERVE
    assert storage.room(3 * gb, 10 * gb, limit=4 * gb) == gb
    assert storage.room(0, gb, limit=4 * gb, reserve=gb) == 0
    assert storage.missing(gb, 3 * gb, 10 * gb, limit=4 * gb) == 0
    assert storage.missing(gb + 1, 3 * gb, 10 * gb, limit=4 * gb) == 1
    assert storage.missing(100, 0, 500, reserve=450) == 50
    # Unknown size: any room is enough to start.
    assert storage.missing(None, 0, 500, reserve=450) == 0
    assert storage.missing(None, 0, 400, reserve=450) > 0
    assert storage.missing(None, 5, 10 * gb, limit=5) > 0


@pytest.mark.parametrize("policy,metered,route,expected", [
    (network.WIFI, False, REMOTE, True),
    (network.WIFI, True, REMOTE, False),
    (network.WIFI, True, LOCAL, False),
    (network.ANY, True, REMOTE, True),
    (network.HOME, False, REMOTE, False),
    (network.HOME, False, LOCAL, True),
    (network.HOME, True, LOCAL, True),
    ("unknown", True, REMOTE, False),
    ("unknown", False, REMOTE, True),
    (network.ANY, False, None, False),
])
def test_network_condition(policy, metered, route, expected):
    assert network.allowed(policy, True, metered, route) is expected
    assert network.allowed(policy, False, metered, route) is False


def test_default_is_wifi_only_and_metered_reads_the_monitor():
    assert network.DEFAULT == network.WIFI

    class Monitor:
        def get_network_metered(self):
            return True
    assert network.metered(Monitor()) is True
    assert network.metered() in (True, False)


def test_a_failed_save_keeps_the_queue_in_memory(tmp_path):
    # A full disk: the directory cannot be made, as a stand-in.
    (tmp_path / "file").write_text("x")
    q = Queue(tmp_path / "file" / "queue.json")
    assert q.add(Job("a", "a"))
    assert q.start("a").state == RUNNING
    assert q.fail("a", "network", "x").state == QUEUED


def test_a_queue_file_of_the_wrong_shape_loads_what_it_can(tmp_path):
    path = tmp_path / "queue.json"
    path.write_text(json.dumps({"version": 1, "jobs": 5}))
    assert len(Queue(path)) == 0
    path.write_text(json.dumps({"version": 1, "jobs": [
        7, {"id": ["x"], "target": "a"}, {"id": "b", "target": 3},
        {"id": "c", "target": "c"}]}))
    assert [job.id for job in Queue(path).jobs()] == ["c"]


@pytest.mark.parametrize("field, value, loaded", [
    ("retry_at", "soon", 0), ("retry_at", None, 0), ("retry_at", True, 0),
    ("retry_at", float("inf"), 0), ("retry_at", float("nan"), 0),
    ("retry_at", 10 ** 400, 0), ("retry_at", 5, 5),
    ("attempts", "2", 0), ("attempts", -3, 0), ("attempts", 2, 2),
    ("size", "7", None), ("size", -1, None), ("size", 7.5, None),
    ("size", 7, 7), ("estimate", [], None), ("missing", {}, 0),
    ("resumable", 0, True), ("resumable", False, False),
    ("published", "yes", False), ("error", 5, ""), ("message", None, ""),
    ("state", "waiting", QUEUED), ("state", ["paused"], QUEUED),
    ("state", "done", QUEUED), ("state", PAUSED, PAUSED)])
def test_a_field_of_the_wrong_type_gets_its_default(tmp_path, clock, field,
                                                    value, loaded):
    path = tmp_path / "queue.json"
    path.write_text(json.dumps({"version": 1, "jobs": [
        {"id": "a", "target": "songs/a", field: value},
        {"id": "b", "target": "songs/b"}]}))
    queue = Queue(path, clock)
    assert [job.id for job in queue.jobs()] == ["a", "b"]
    assert getattr(queue.get("a"), field) == loaded
    # What the workers do with every entry.
    assert queue.next() is not None and queue.wait() == 0
    queue.fail("a", "network", "x")
    assert Queue(path, clock).get("a").error == "network"


def test_a_read_error_keeps_the_queue_file(tmp_path, clock, monkeypatch):
    path = tmp_path / "queue.json"
    Queue(path, clock).add(Job("a", "songs/a"))
    good = path.read_text()
    read_text = type(path).read_text

    def fail(self, *args, **kwargs):
        raise OSError(errno.EIO, "Input/output error")

    monkeypatch.setattr(type(path), "read_text", fail)
    queue = Queue(path, clock)
    monkeypatch.setattr(type(path), "read_text", read_text)
    assert len(queue) == 0
    assert [job.id for job in Queue(path, clock).jobs()] == ["a"]
    # Written only now, with the unread file set aside.
    queue.add(Job("b", "songs/b"))
    assert [job.id for job in Queue(path, clock).jobs()] == ["b"]
    assert (tmp_path / "queue.unread").read_text() == good
