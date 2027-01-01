"""tasks.run delivers its result while the window keeps redrawing, and what
a call refers to is freed on the main loop (needs a display)."""
import threading
import time

import gi
import pytest

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

from phosh_toolkit import tasks  # noqa: E402
from phosh_toolkit.http import NETWORK, HttpError  # noqa: E402
from phosh_toolkit.testing import run_until  # noqa: E402


class SlowFrames(Gtk.Widget):
    """Redraws on every frame and takes longer than a 60 Hz frame to draw,
    like a spinner on a busy phone or under software rendering in CI."""

    def __init__(self):
        super().__init__(vexpand=True)
        self.add_tick_callback(lambda widget, clock: widget.queue_draw() or True)

    def do_snapshot(self, snapshot):
        time.sleep(0.03)


def test_result_arrives_while_frames_are_slow():
    window = Gtk.Window(default_width=360, default_height=720)
    window.set_child(SlowFrames())
    window.present()
    try:
        run_until(lambda: window.get_mapped())
        # A few frames, so the frame clock runs behind.
        frames = window.get_frame_clock().get_frame_counter()
        run_until(lambda: window.get_frame_clock().get_frame_counter() > frames + 3)
        answers = []
        tasks.run(lambda: 42, lambda result, error: answers.append((result, error)))
        run_until(lambda: answers, timeout=3)     # never as an idle source
        assert answers == [(42, None)]
    finally:
        window.destroy()


class Page(Gtk.Box):
    """Closed while its call runs: only the call still refers to it."""

    def load(self):
        return 1

    def fail(self):
        raise HttpError(NETWORK, "No answer")

    def arrived(self, result, error):
        pass


@pytest.fixture
def slow_post(monkeypatch):
    """(posted, resume): the worker sets `posted` right after it has
    posted its result and stops there until `resume` is set, so the main
    loop can always be first."""
    posted, resume = threading.Event(), threading.Event()
    idle_add = GLib.idle_add

    def post(*args, **kwargs):
        idle_add(*args, **kwargs)
        del args, kwargs            # only the worker's own references count
        posted.set()
        resume.wait(10)

    monkeypatch.setattr(GLib, "idle_add", post)
    yield posted, resume
    resume.set()


@pytest.mark.parametrize("call", [
    lambda page, done: ((lambda: 1), page.arrived),
    lambda page, done: (page.load, done),
    lambda page, done: ((lambda widget: 1), done, page),
    lambda page, done: ((lambda pages: pages.pop()), done, [page]),
    lambda page, done: (page.fail, done),       # in the error's traceback
], ids=["done", "fn", "argument", "result", "error"])
def test_a_widget_is_freed_on_the_main_loop(slow_post, call):
    posted, resume = slow_post
    page, freed = Page(), []
    page.weak_ref(lambda: freed.append(threading.current_thread()))
    tasks.run(*call(page, lambda result, error: None))
    del page
    assert posted.wait(10)
    while GLib.MainContext.default().iteration(False):
        pass
    resume.set()
    run_until(lambda: freed)
    assert freed == [threading.main_thread()]


def test_answers_follow_one_another():
    """`after` waits for the other call, then() for the end of its own."""
    go_on, order = threading.Event(), []

    def first():
        assert go_on.wait(10)
        order.append("first")

    one = tasks.Answer(first, lambda *_: order.append("first done"))
    two = tasks.Answer(order.append, lambda *_: order.append("second done"),
                       "second", after=one)
    two.then(lambda: order.append("waited"))
    assert not one.arrived and not two.arrived
    go_on.set()
    run_until(lambda: "waited" in order)
    assert one.arrived and two.arrived
    assert order == ["first", "first done", "second", "second done", "waited"]
    two.then(lambda: order.append("at once"))
    assert order[-1] == "at once"
