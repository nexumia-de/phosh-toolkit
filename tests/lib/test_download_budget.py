"""The space limit shared by running downloads (no network)."""
import threading

import pytest

from phosh_toolkit import download_budget
from phosh_toolkit.download_budget import Budget
from phosh_toolkit.download_storage import used

FREE = 10 ** 9


def test_running_jobs_count_their_growth_and_their_remaining_bytes(tmp_path):
    (tmp_path / "old").write_bytes(b"x" * 100)
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    budget = Budget(lambda: used(tmp_path))
    assert budget.claim("a", a, 400, 400, FREE, 1000, 0) == 0
    # a still expects 400 bytes: b's 600 do not fit beside them.
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 100
    assert budget.claim("b", b, 500, 500, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 150)
    b.write_bytes(b"x" * 200)
    # used 100 + 150 + 200, a's outstanding 250 counts against b.
    assert budget.room("b", FREE, 1000, 0) == 1000 - 450 - 250
    assert budget.room("a", FREE, 1000, 0) == 1000 - 450 - 300
    # a finishes: its part becomes the file, its bytes stay counted.
    a.write_bytes(b"x" * 400)
    budget.publishing("a", tmp_path / "a")
    a.replace(tmp_path / "a")
    budget.release("a")
    assert budget.room("b", FREE, 1000, 0) == 1000 - 700
    # b is cancelled and its part removed: the room comes back.
    b.unlink()
    budget.release("b")
    assert budget.claim("c", tmp_path / ".c.part", None, None,
                        FREE, 1000, 0) == 0
    assert budget.room("c", FREE, 1000, 0) == 1000 - 500


def test_without_a_limit_only_the_disk_counts(tmp_path):
    budget = Budget(lambda: 0)
    assert budget.claim("a", tmp_path / "a", 10 ** 12, 10 ** 12,
                        FREE, None, 0) == 10 ** 12 - FREE


def test_a_job_that_ends_during_the_count_is_counted_again(tmp_path):
    # used() runs without the budget's lock: release() from another
    # worker (which holds the engine's lock) does not wait for it.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    counts = []

    def count():
        counts.append(used(tmp_path))
        if len(counts) == 2:        # b's count: a finishes meanwhile
            a.write_bytes(b"x" * 400)
            budget.publishing("a", tmp_path / "a")
            a.replace(tmp_path / "a")
            worker = threading.Thread(target=budget.release, args=("a",),
                                      daemon=True)
            worker.start()
            worker.join(5)
            assert not worker.is_alive(), "release() waits for used()"
        return counts[-1]
    budget = Budget(count)
    assert budget.claim("a", a, 400, 400, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 300)
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    assert counts == [0, 300, 400]
    assert budget.room("b", FREE, 1000, 0) == 600


def _count_during(tmp_path, meanwhile):
    """(budget, counts): `meanwhile()` runs at the start of the second
    count, before the files are counted."""
    counts = []

    def count():
        if len(counts) == 1:
            meanwhile()
        counts.append(used(tmp_path))
        return counts[-1]
    return Budget(count), counts


def test_a_part_a_restart_removes_during_the_count_is_counted_again(tmp_path):
    # a server without ranges answers 200 to a's Range request while b
    # starts: used() no longer sees a's old part.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 300)
    budget, counts = _count_during(tmp_path, a.unlink)
    assert budget.claim("a", a, 400, 100, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    assert counts == [300, 0, 0]
    # a expects its 400 bytes again; without the second count b had 900.
    assert budget.room("b", FREE, 1000, 0) == 600
    a.write_bytes(b"x" * 400)
    assert budget.room("b", FREE, 1000, 0) == 600


def test_a_restarted_part_that_outgrows_the_old_one_is_counted_again(tmp_path):
    # Like above, but at the end of a slow count the new part is larger
    # than the old one: only a's room check in between saw it gone.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 300)
    counts = []

    def count():
        if len(counts) == 1:
            a.unlink()
        counts.append(used(tmp_path))
        if len(counts) == 2:
            budget.room("a", FREE, 1000, 0)     # as fetch() does
            a.write_bytes(b"x" * 350)
        return counts[-1]
    budget = Budget(count)
    assert budget.claim("a", a, 400, 100, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    assert counts == [300, 0, 350]
    assert budget.room("b", FREE, 1000, 0) == 600


def test_a_part_that_grows_during_the_count_is_not_counted_again(tmp_path):
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 100)
    budget, counts = _count_during(tmp_path,
                                   lambda: a.write_bytes(b"x" * 200))
    assert budget.claim("a", a, 400, 300, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 500, 500, FREE, 1000, 0) == 0
    # Its 100 new bytes count twice until the next count, never missed.
    assert counts == [100, 200]
    assert budget.room("b", FREE, 1000, 0) == 1000 - 300 - 200


@pytest.mark.parametrize("during", [True, False])
def test_a_file_published_before_its_release_is_counted_once(tmp_path, during):
    # a's part becomes its file during b's count (or just before it), and
    # the engine releases a only after b started.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"

    def publish():
        budget.publishing("a", tmp_path / "a")
        a.replace(tmp_path / "a")
    budget, counts = _count_during(tmp_path, publish if during else int)
    assert budget.claim("a", a, None, None, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 300)
    assert budget.room("a", FREE, 1000, 0) == 700
    a.write_bytes(b"x" * 400)
    if not during:
        publish()
    assert budget.claim("b", b, 500, 500, FREE, 1000, 0) == 0
    budget.release("a")
    assert set(counts[1:]) == {400}
    assert budget.room("b", FREE, 1000, 0) == 600


def test_a_restarted_job_that_publishes_after_the_count_is_counted(tmp_path):
    # The part a restart removed is not a published file: release() adds
    # what the job published after the count.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 300)
    budget, counts = _count_during(tmp_path, a.unlink)
    assert budget.claim("a", a, 400, 100, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 500, 500, FREE, 1000, 0) == 0
    assert budget.room("a", FREE, 1000, 0) == 500
    a.write_bytes(b"x" * 400)
    budget.publishing("a", tmp_path / "a")
    a.replace(tmp_path / "a")
    budget.release("a")
    assert counts == [300, 0, 0]
    assert budget.room("b", FREE, 1000, 0) == 600


def test_a_job_is_not_refused_for_bytes_counted_twice(tmp_path):
    # a grows by 100 while b, which does not fit, is counted (#239).
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 100)
    budget, counts = _count_during(tmp_path,
                                   lambda: a.write_bytes(b"x" * 200))
    assert budget.claim("a", a, 450, 350, FREE, 500, 0) == 0
    assert budget.claim("b", b, 400, 400, FREE, 500, 0) > 0
    a.write_bytes(b"x" * 300)
    # Enough for the next chunk: no count.
    assert budget.room("a", FREE, 500, 0, 50) == 100
    assert counts == [100, 200]
    # Not enough for this one, but only by what was counted twice.
    assert budget.room("a", FREE, 500, 0, 150) == 200
    assert counts == [100, 200, 300]
    # Exact now: what does not fit is refused without another count.
    assert budget.room("a", FREE, 500, 0, 201) == 200
    assert counts == [100, 200, 300]


def test_a_job_that_fits_starts_beside_one_that_grows(tmp_path):
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 100)
    budget, counts = _count_during(tmp_path,
                                   lambda: a.write_bytes(b"x" * 200))
    assert budget.claim("a", a, 400, 300, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    assert counts == [100, 200, 200]
    assert budget.room("b", FREE, 1000, 0, 600) == 600


def test_growth_after_the_part_was_counted_is_not_missed_at_the_start(
        tmp_path):
    # used() saw a's part before it grew: b must not start into room
    # that a's new bytes took.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 100)
    counts = []

    def count():
        counts.append(used(tmp_path))
        if len(counts) == 2:
            a.write_bytes(b"x" * 200)
        return counts[-1]
    budget = Budget(count)
    assert budget.claim("a", a, 400, 300, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 700, 700, FREE, 1000, 0) == 100


def test_the_others_write_nothing_while_it_is_counted_again(tmp_path):
    # Else a slow count of a large library is never exact.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 100)
    counts, workers, answers = [], [], []

    def write():
        answers.append(budget.room("a", FREE, 1000, 0, 50))
        a.write_bytes(b"x" * 250)

    def count():
        if len(counts) == 1:
            a.write_bytes(b"x" * 200)
        if len(counts) == 2:
            workers.append(threading.Thread(target=write, daemon=True))
            workers[0].start()
            workers[0].join(0.2)
            assert workers[0].is_alive() and not answers
        counts.append(used(tmp_path))
        return counts[-1]
    budget = Budget(count)
    assert budget.claim("a", a, 400, 300, FREE, 1000, 0) == 0
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    workers[0].join(5)
    assert not workers[0].is_alive()
    assert counts == [100, 200, 200]
    assert answers and answers[0] >= 50


def test_a_count_that_fails_lets_the_others_go_on(tmp_path):
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    a.write_bytes(b"x" * 100)
    counts = []

    def count():
        counts.append(1)
        if len(counts) == 2:
            a.write_bytes(b"x" * 200)
        if len(counts) == 3:
            raise OSError("card removed")
        return used(tmp_path)
    budget = Budget(count)
    assert budget.claim("a", a, 400, 300, FREE, 1000, 0) == 0
    with pytest.raises(OSError):
        budget.claim("b", b, 600, 600, FREE, 1000, 0)
    worker = threading.Thread(target=budget.room, daemon=True,
                              args=("a", FREE, 1000, 0, 50))
    worker.start()
    worker.join(5)
    assert not worker.is_alive()


def test_a_chunk_written_while_the_parts_are_read_is_not_missed(
        tmp_path, monkeypatch):
    # a grows after every reading of its part. It will have 400 bytes in
    # the end, so that is what it takes, however far it is.
    a = tmp_path / ".a.part"
    budget = Budget(lambda: used(tmp_path))
    assert budget.claim("a", a, 400, 400, FREE, 1000, 0) == 0
    read = download_budget._size

    def grow_after(path):
        size = read(path)
        a.write_bytes(b"x" * min(size + 50, 400))
        return size
    monkeypatch.setattr(download_budget, "_size", grow_after)
    assert budget.room("b", FREE, 1000, 0) == 600


@pytest.mark.parametrize("total", [400, 700, None])
def test_a_job_that_starts_while_another_is_published_fits(tmp_path, total):
    # a's part is its file already, the engine has not released a yet
    # (#250). 700: an estimate that was too high.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    budget = Budget(lambda: used(tmp_path))
    assert budget.claim("a", a, total, total, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 400)
    budget.room("a", FREE, 1000, 0)
    budget.publishing("a", tmp_path / "a")
    a.rename(tmp_path / "a")
    assert budget.claim("b", b, 601, 601, FREE, 1000, 0) == 1
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    assert budget.room("b", FREE, 1000, 0) == 600
    budget.release("a")
    assert budget.room("b", FREE, 1000, 0) == 600


def test_a_part_published_during_the_count_is_counted_again(tmp_path):
    # used() may have looked for the file before it had its name.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    counts = []

    def count():
        counts.append(used(tmp_path))
        if len(counts) == 2:
            budget.publishing("a", tmp_path / "a")
            a.rename(tmp_path / "a")
            counts[-1] = 0
        return counts[-1]
    budget = Budget(count)
    assert budget.claim("a", a, 400, 400, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 400)
    assert budget.claim("b", b, 601, 601, FREE, 1000, 0) == 1
    assert counts == [0, 0, 400]


def test_a_published_file_that_a_cancel_removes_gives_its_room_back(tmp_path):
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    budget = Budget(lambda: used(tmp_path))
    assert budget.claim("a", a, 400, 400, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 400)
    budget.publishing("a", tmp_path / "a")
    a.rename(tmp_path / "a")
    assert budget.claim("b", b, 600, 600, FREE, 1000, 0) == 0
    (tmp_path / "a").unlink()
    budget.release("a")
    assert budget.room("b", FREE, 1000, 0) == 1000


def test_a_part_that_could_not_be_published_stays_counted(tmp_path):
    # The user's folder has another file of that name: the part stays.
    a, b = tmp_path / ".a.part", tmp_path / ".b.part"
    (tmp_path / "a").write_bytes(b"x" * 50)
    budget = Budget(lambda: used(tmp_path))
    assert budget.claim("a", a, 400, 400, FREE, 1000, 0) == 0
    a.write_bytes(b"x" * 400)
    budget.publishing("a", tmp_path / "a")
    assert budget.claim("b", b, 551, 551, FREE, 1000, 0) == 1
    assert budget.claim("b", b, 550, 550, FREE, 1000, 0) == 0
    budget.release("a")
    assert budget.room("b", FREE, 1000, 0) == 550
