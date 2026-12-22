"""The space limit shared by running downloads (no network)."""
import threading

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
    a.unlink()
    (tmp_path / "a").write_bytes(b"x" * 400)
    budget.release("a", 400)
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
            a.unlink()
            (tmp_path / "a").write_bytes(b"x" * 400)
            worker = threading.Thread(target=budget.release, args=("a", 400),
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
