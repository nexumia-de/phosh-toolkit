"""safe_name() and a download folder outside the app: queue.json in a
state directory, hidden parts, a folder that is gone. The file system
behind a microSD card (exFAT) is not tested here, see
docs/downloads.md#on-fat-and-exfat."""
import os
import threading

import pytest
from download_server import DownloadServer
from phosh_toolkit import download_attempt
from phosh_toolkit import download_storage as storage
from phosh_toolkit.download_fetch import part_path
from phosh_toolkit.download_queue import Queue
from phosh_toolkit.downloads import FOLDER, Downloader, Job
from phosh_toolkit.http import Client
from test_downloads import DATA, Events, wait_for

# -- safe_name ----------------------------------------------------------


@pytest.mark.parametrize("text, expected", [
    ("Song", "Song"),
    ("AC/DC", "AC_DC"),
    ('What? <Now>: "A|B*C\\D"', "What_ _Now__ _A_B_C_D_"),
    ("..hidden", "hidden"),
    ("...", "Unknown"),
    ("", "Unknown"),
    (None, "Unknown"),
    ("a\x00b\x1fc\x7fd\ne", "a b c d e"),
    ("Title. . ", "Title"),
    ("  two   spaces ", "two spaces"),
    ("Café", "Café"),
    ("Cafe\u0301", "Café"),
])
def test_safe_name_makes_a_name_every_file_system_accepts(text, expected):
    assert storage.safe_name(text) == expected


def test_safe_name_never_returns_a_path_that_leaves_a_folder(tmp_path):
    for text in ("..", "../x", "/etc/passwd", "a/../../b", "\\..\\x"):
        name = storage.safe_name(text)
        assert "/" not in name and not name.startswith(".")
        assert storage.resolve(tmp_path, name).parent == tmp_path.resolve()


def test_safe_name_is_at_most_255_bytes_with_room_for_the_part_file():
    for text in ("a" * 1000, "é" * 1000, "日本語" * 200, "😀" * 300):
        for suffix in ("", "flac", ".opus", "no dot!"):
            name = storage.safe_name(text, suffix)
            assert len(name.encode()) <= storage.NAME_LIMIT
            hidden = f".{name}.part.json.tmp"
            assert len(hidden.encode()) <= storage.MAX_NAME
            name.encode().decode("utf-8")      # cut on a character
    assert storage.safe_name("a" * 1000, "flac").endswith("a.flac")
    assert storage.safe_name("x", "no dot!") == "x"


def test_safe_name_cut_does_not_leave_a_trailing_dot_or_space():
    text = "a" * (storage.NAME_LIMIT - 1) + ". b"
    assert not storage.safe_name(text).endswith((".", " "))


def test_unique_name_numbers_collisions_and_ignores_case():
    assert storage.unique_name("A.flac", []) == "A.flac"
    taken = ["A.flac", "a (2).FLAC"]
    assert storage.unique_name("a.flac", taken) == "a (3).flac"
    assert storage.unique_name("Title", ["title"]) == "Title (2)"
    assert storage.unique_name("a.b c", {"a.b c"}) == "a.b c (2)"
    assert storage.unique_name("x.flac", lambda n: n != "x (4).flac") == \
        "x (4).flac"
    long = storage.safe_name("a" * 300, "flac")
    again = storage.unique_name(long, {long})
    assert again != long and len(again.encode()) <= storage.NAME_LIMIT


def test_resolve_still_refuses_what_leaves_the_root(tmp_path):
    root = tmp_path / "Music"
    root.mkdir()
    (tmp_path / "out").mkdir()
    (root / "link").symlink_to(tmp_path / "out")
    for target in ("../x", "/etc/x", "link/x", "a/../../x", "."):
        with pytest.raises(ValueError):
            storage.resolve(root, target)


def test_hidden_parts(tmp_path):
    target = tmp_path / "A" / "B" / "01 Song.flac"
    assert part_path(target).name == ".01 Song.flac.part"
    assert part_path(target).parent == target.parent


def test_remove_parts_keeps_everything_else(tmp_path):
    (tmp_path / "A").mkdir()
    keep = [tmp_path / "A" / "x.flac", tmp_path / "A" / "a.part",
            tmp_path / "other.txt"]
    for path in keep:
        path.write_text("x")
    for name in (".x.flac.part", ".x.flac.part.json"):
        (tmp_path / "A" / name).write_text("x")
    storage.remove_parts(tmp_path)
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == \
        ["a.part", "other.txt", "x.flac"]


def test_root_problem(tmp_path):
    assert storage.root_problem(tmp_path) is None
    assert "not there" in storage.root_problem(tmp_path / "card")
    assert not (tmp_path / "card").exists()
    if os.geteuid() != 0:
        tmp_path.chmod(0o500)
        try:
            assert "written" in storage.root_problem(tmp_path)
        finally:
            tmp_path.chmod(0o700)

# -- Downloader with a folder of the user's -----------------------------


@pytest.fixture
def files():
    s = DownloadServer({"/a": DATA, "/b": DATA}).start()
    yield s
    s.stop()


def folder_downloader(files, tmp_path, **kwargs):
    http = Client("Test/1.0 (+https://example.org)")
    events = Events()
    state = tmp_path / "data"
    root = tmp_path / "run" / "media" / "CARD" / "Music"
    root.mkdir(parents=True, exist_ok=True)
    queue = Queue(state / "queue.json", backoff=lambda attempts: 0.05)
    downloader = Downloader(
        root, lambda job, headers, cancellable=None: http.open(
            "GET", files.url + "/" + job.id, headers,
            cancellable=cancellable),
        events, queue=queue, reserve=0, state_dir=state, external=True,
        **kwargs)
    downloader.events = events
    return downloader


def test_queue_json_stays_out_of_the_users_folder(files, tmp_path):
    d = folder_downloader(files, tmp_path)
    try:
        d.add(Job("a", "Artist/Album/01 Song.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(lambda: d.events.done("a"))
    finally:
        d.stop()
    names = sorted(str(p.relative_to(d.root)) for p in d.root.rglob("*"))
    assert names == ["Artist", "Artist/Album",
                     "Artist/Album/01 Song.flac"]
    assert (tmp_path / "data" / "queue.json").is_file()


def test_the_default_keeps_queue_json_in_the_root(tmp_path):
    d = Downloader(tmp_path / "offline", lambda *a: None)
    assert d.queue.path == tmp_path / "offline" / "queue.json"


def test_a_part_is_hidden_while_downloading(files, tmp_path):
    d = folder_downloader(files, tmp_path)
    target = d.root / "A" / "x.flac"
    part_path(target).parent.mkdir()
    part_path(target).write_bytes(DATA[:10])
    assert [p.name for p in target.parent.iterdir()] == [".x.flac.part"]


def test_a_missing_folder_blocks_the_queue_and_resume_goes_on(files,
                                                              tmp_path):
    d = folder_downloader(files, tmp_path)
    gone = d.root.with_name("Gone")
    d.root.rename(gone)         # the card is out
    try:
        d.add(Job("a", "A/x.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(lambda: d.blocked is not None)
        assert d.blocked.kind == FOLDER
        assert not d.root.exists()          # never created
        assert [j.id for j in d.jobs()] == ["a"]    # queue kept
        assert d.events.of("a", "failed") == []
        gone.rename(d.root)                 # card back
        d.resume()
        assert d.blocked is None
        wait_for(lambda: d.events.done("a"))
        assert (d.root / "A" / "x.flac").read_bytes() == DATA
    finally:
        d.stop()


def hold_report(monkeypatch, job_id):
    """The first attempt at `job_id` ends, but its worker reports that
    only when `report` is set; `ended` says the attempt is over."""
    ended, report = threading.Event(), threading.Event()
    real = download_attempt.run

    def run(engine, job, *args):
        try:
            return real(engine, job, *args)
        finally:
            if job.id == job_id and not ended.is_set():
                ended.set()
                report.wait(20)
    monkeypatch.setattr(download_attempt, "run", run)
    return ended, report


def test_a_late_report_of_the_missing_folder_does_not_block_again(
        files, tmp_path, monkeypatch):
    # nexumia-de/nauta#157: the second worker found the folder missing
    # as well, but said so only after resume().
    ended, report = hold_report(monkeypatch, "b")
    d = folder_downloader(files, tmp_path, workers=2)
    gone = d.root.with_name("Gone")
    d.root.rename(gone)
    try:
        d.add(Job("b", "b.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(ended.is_set)
        d.add(Job("a", "a.flac", size=len(DATA)))
        wait_for(lambda: d.blocked is not None)
        gone.rename(d.root)
        d.resume()
        report.set()
        wait_for(lambda: d.events.done("a", "b"), 5)
        assert d.blocked is None
        assert d.events.of("b", "failed") == []
    finally:
        report.set()
        d.stop()


def test_a_folder_still_missing_after_resume_blocks_again(
        files, tmp_path, monkeypatch):
    # The late report is ignored, the next attempt's is not.
    ended, report = hold_report(monkeypatch, "b")
    d = folder_downloader(files, tmp_path, workers=2)
    d.root.rename(d.root.with_name("Gone"))
    try:
        d.add(Job("b", "b.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(ended.is_set)
        d.resume()
        report.set()
        wait_for(lambda: d.blocked is not None, 5)
        assert d.blocked.kind == FOLDER
        assert [j.state for j in d.jobs()] == ["queued"]
        assert not d.root.exists()
    finally:
        report.set()
        d.stop()


def test_a_write_error_after_the_card_went_blocks(files, tmp_path):
    d = folder_downloader(files, tmp_path)
    gone = d.root.with_name("Gone")
    job = Job("a", "x.flac")
    d.queue.add(job)
    d.queue.start("a")
    d.root.rename(gone)
    changed = d._finished(job, OSError(5, "I/O error"))
    assert d.blocked.kind == FOLDER
    assert d.jobs()[0].state == "queued"
    assert changed[-1] is None


def test_used_can_count_the_apps_own_files_only(tmp_path):
    (tmp_path / "other.mp3").write_bytes(b"x" * 1000)
    d = Downloader(tmp_path, lambda *a: None, used=lambda: 42)
    assert d.used() == 42
    assert Downloader(tmp_path, lambda *a: None).used() >= 1000


def test_the_apps_own_missing_root_is_still_made_on_first_use(files,
                                                              tmp_path):
    http = Client("Test/1.0 (+https://example.org)")
    d = Downloader(tmp_path / "new" / "offline",
                   lambda job, h, cancellable=None: http.open(
                       "GET", files.url + "/" + job.id, h,
                       cancellable=cancellable),
                   Events(), reserve=0)
    try:
        d.add(Job("a", "a", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(lambda: (d.root / "a").is_file())
    finally:
        d.stop()


def test_a_file_that_appeared_meanwhile_is_kept(files, tmp_path):
    d = folder_downloader(files, tmp_path)
    mine = d.root / "Artist" / "Album" / "01 Song.flac"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"copied by the user")     # size differs from DATA
    try:
        d.add(Job("a", "Artist/Album/01 Song.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(lambda: d.queue.get("a").state == "failed")
    finally:
        d.stop()
    job = d.queue.get("a")
    assert job.error == "exists"
    assert mine.read_bytes() == b"copied by the user"


def _no_request(job, headers, cancellable=None):
    raise AssertionError("no request expected")


def test_a_user_file_of_the_expected_size_is_exists_not_done(files,
                                                            tmp_path):
    d = folder_downloader(files, tmp_path)
    mine = d.root / "Artist" / "01 Song.flac"
    mine.parent.mkdir(parents=True)
    mine.write_bytes(b"x" * len(DATA))      # the expected size
    d.open_request = _no_request
    try:
        d.add(Job("a", "Artist/01 Song.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(lambda: d.queue.get("a").state == "failed")
    finally:
        d.stop()
    job = d.queue.get("a")
    assert job.error == "exists" and not job.published
    assert d.events.of("a", "done") == []
    assert mine.read_bytes() == b"x" * len(DATA)
    assert not part_path(mine).exists()


def test_a_finished_publish_still_counts_after_a_restart(files, tmp_path):
    d = folder_downloader(files, tmp_path)
    d.queue.remove = lambda job_id: None    # the app dies before this
    target = d.root / "A" / "x.flac"
    try:
        d.add(Job("a", "A/x.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        wait_for(lambda: d.events.done("a"))
    finally:
        d.stop()
    assert target.read_bytes() == DATA
    queue = Queue(tmp_path / "data" / "queue.json")
    assert queue.get("a").published
    d2 = folder_downloader(files, tmp_path)
    d2.open_request = _no_request
    try:
        d2.start()
        d2.set_allowed(True)
        wait_for(lambda: d2.events.done("a"))
    finally:
        d2.stop()
    assert target.read_bytes() == DATA
    assert d2.queue.get("a") is None


def test_a_crash_before_the_publish_does_not_adopt_a_foreign_file(
        files, tmp_path):
    d = folder_downloader(files, tmp_path)
    target = d.root / "x.flac"
    target.write_bytes(b"y" * len(DATA))
    part_path(target).write_bytes(DATA)     # complete, not published
    d.queue.add(Job("a", "x.flac", size=len(DATA)))
    d.queue.get("a").published = True       # crash after the flag
    d.queue.save()
    d.open_request = _no_request
    try:
        d.start()
        d.set_allowed(True)
        wait_for(lambda: d.queue.get("a").state == "failed")
    finally:
        d.stop()
    assert d.queue.get("a").error == "exists"
    assert target.read_bytes() == b"y" * len(DATA)
    assert part_path(target).read_bytes() == DATA


def test_a_publish_error_clears_the_flag_so_a_foreign_file_is_exists(
        files, tmp_path, monkeypatch):
    from phosh_toolkit import download_fetch
    real = download_fetch.publish_new

    def broken(part, target):
        raise OSError(5, "I/O error")

    monkeypatch.setattr(download_fetch, "publish_new", broken)
    d = folder_downloader(files, tmp_path)
    target = d.root / "x.flac"
    try:
        d.add(Job("a", "x.flac", size=len(DATA)))
        d.start()
        d.set_allowed(True)
        # get() takes the engine's lock: the queue is saved by then.
        wait_for(lambda: d.get("a").state == "failed")
        assert d.queue.get("a").error == "file"
        assert not d.queue.get("a").published
        assert not Queue(tmp_path / "data" / "queue.json").get("a").published
        d.cancel("a")                       # the part is discarded
        assert not part_path(target).exists()
        monkeypatch.setattr(download_fetch, "publish_new", real)
        d.add(Job("a", "x.flac", size=len(DATA)))
        target.write_bytes(b"y" * len(DATA))    # a foreign file appears
        d.open_request = _no_request
        wait_for(lambda: d.queue.get("a").state == "failed")
    finally:
        d.stop()
    assert d.queue.get("a").error == "exists"
    assert target.read_bytes() == b"y" * len(DATA)


def test_cancel_clears_the_flag_of_the_job(files, tmp_path):
    d = folder_downloader(files, tmp_path)
    job = Job("a", "x.flac", size=len(DATA))
    d.add(job)
    queued = d.queue.get("a")
    queued.published = True
    assert d.cancel("a")
    assert not queued.published
    d.add(queued)
    assert not d.queue.get("a").published
