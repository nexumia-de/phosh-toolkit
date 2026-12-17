"""tasks.run delivers its result while the window keeps redrawing (needs a
display)."""
import time

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk  # noqa: E402

from phosh_toolkit import tasks  # noqa: E402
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
