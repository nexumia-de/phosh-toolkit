"""The cycle collector runs on the main loop, never on a worker (needs a
display). What this does not show: the crash itself, which needs a page
freed at the wrong moment while the main thread draws."""
import gc
import subprocess
import sys
import threading

import gi
import pytest

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from phosh_toolkit import collector, tasks  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402


class Page(Gtk.Box):
    """Refers to itself, as a page does whose own method handles one of
    its signals: only the collector frees it."""

    def __init__(self):
        super().__init__()
        self.connect("map", self.on_map)

    def on_map(self, page):
        pass


def test_a_closed_page_is_freed_on_the_main_loop():
    answers, freed, kept = [], [], []
    tasks.run(lambda: 1, lambda result, error: answers.append(result))
    run_until(lambda: answers)      # the main loop runs
    page = Page()
    page.weak_ref(lambda: freed.append(threading.current_thread()))
    del page
    # Far more than what makes Python collect by itself.
    worker = threading.Thread(
        target=lambda: kept.extend([] for _ in range(20_000)))
    worker.start()
    worker.join()
    assert freed == []
    run_until(lambda: freed, collector.EVERY + 10)
    assert freed == [threading.main_thread()]


@pytest.fixture
def runs(monkeypatch):
    """The generations collected; `runs.allocated` is what gc reports."""
    class Runs(list):
        allocated = 0
    runs = Runs()
    monkeypatch.setattr(gc, "collect", lambda generation=2: runs.append(generation))
    monkeypatch.setattr(gc, "get_count", lambda: (runs.allocated, 0, 0))
    monkeypatch.setattr(collector, "_since_full", 0)
    return runs


def test_an_idle_app_collects_nothing(runs):
    runs.allocated = collector.YOUNG
    for _ in range(1000):
        collector._tick()
    assert runs == []


def test_all_objects_are_looked_at_after_enough_young_ones(runs):
    runs.allocated = collector.FULL // 4
    for _ in range(10):
        collector._tick()
    assert runs == [1, 1, 1, 1, 2] * 2


def test_without_a_main_loop_python_collects_by_itself():
    code = "import gc; from phosh_toolkit import tasks; " \
           "tasks.run(lambda: 1).result(); print(gc.isenabled())"
    result = subprocess.run([sys.executable, "-c", code], capture_output=True,
                            text=True, env={"PYTHONPATH": ":".join(sys.path)})
    assert result.stdout.strip() == "True", result.stderr
