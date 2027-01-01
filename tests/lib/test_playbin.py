"""Stopping a player never freezes the app (#211, #314). Each test runs its
players in a process of its own: a deadlock is a failed test there, not
a hung run here. Fake sinks and a local file, no real screen or sound."""
import subprocess
import sys
from pathlib import Path

import gi
import pytest

from phosh_toolkit.media import init

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

init()
# 30 s of video, two audio tracks and an embedded subtitle.
TRACKS = Path(__file__).resolve().parent / "data" / "tracks.mkv"
LIB = Path(__file__).resolve().parents[2] / "lib"
missing = [e for e in ("playbin3", "matroskademux", "vorbisdec", "vp8dec")
           if Gst.ElementFactory.find(e) is None]
pytestmark = pytest.mark.skipif(bool(missing), reason=f"GStreamer lacks {missing}")

PLAYERS = """
import sys, time
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst
from phosh_toolkit.media import Media

context = GLib.MainContext.default()
context.acquire()

def player():
    media = Media(sys.argv[2], video=False)
    for name in ("audio_sink", "video_sink"):
        sink = Gst.ElementFactory.make("fakesink", None)
        sink.props.sync = True
        setattr(media.pipeline.props, name, sink)
    return media

def spin(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        context.iteration(False) or time.sleep(0.001)
"""


def run(code):
    try:
        result = subprocess.run(
            [sys.executable, "-c", PLAYERS + code, str(LIB), TRACKS.as_uri()],
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
    except subprocess.TimeoutExpired as hung:
        pytest.fail(f"stop() hung after {(hung.stdout or b'').decode().split()}")
    assert result.returncode == 0, result.stderr[-2000:]
    return result.stdout.split()


def test_a_stop_right_after_the_start_returns():
    """urisourcebin's typefind thread waited for the state lock the stop
    held, the stop for that thread. Without the wait in shut_down() 12 of
    15 runs hung within 100 players: a lost fix can still pass once."""
    assert run("""
for n in range(100):
    media = player()
    media.play()
    media.stop()
    print(n, flush=True)
""")[-1] == "99"


def test_a_paused_video_with_a_subtitle_stops():
    """playbin3 selects the subtitle before Media can choose the streams.
    Its overlay was then removed around the waiting video, and stop()
    hung in some runs; so there must be no overlay in any."""
    assert set(run("""
for n in range(8):
    media = player()
    media.pause()
    # Shows the first frame before the main loop sees the streams.
    assert media.pipeline.get_state(10 * Gst.SECOND)[1] == Gst.State.PAUSED
    found = media.pipeline.iterate_all_by_element_factory_name(
        "subtitleoverlay").next()[0]
    print("overlay" if found == Gst.IteratorResult.OK else "plain", flush=True)
    spin(0.3)
    media.stop()
""")) == {"plain"}


def test_a_video_sink_that_needs_the_main_thread_does_not_block_a_stop():
    """gtk4paintablesink asks the main thread for the display on its way
    to READY. playsink made that step on a streaming thread, holding the
    lock stop() waited for on the main thread (#314). The stand-in asks
    and waits in the same way; the real sink is not on the CI host."""
    done = run("""
import threading
from gi.repository import GObject
from phosh_toolkit.media import init

init()
main = threading.get_ident()
asked = []

class AskingSink(Gst.Bin):
    __gstmetadata__ = ("Asking sink", "Sink/Video", "Needs the main thread", "tests")

    def __init__(self):
        super().__init__()
        sink = Gst.ElementFactory.make("fakesink", None)
        sink.props.sync = True
        self.add(sink)
        self.add_pad(Gst.GhostPad.new("sink", sink.get_static_pad("sink")))

    def do_change_state(self, transition):
        if transition == Gst.StateChange.NULL_TO_READY:
            asked.append(threading.get_ident() == main)
            if threading.get_ident() != main:
                answer = threading.Event()
                GLib.idle_add(answer.set)
                answer.wait()
        return Gst.Bin.do_change_state(self, transition)

GObject.type_register(AskingSink)
for n in range(5):
    media = player()
    sink = media.pipeline.props.video_sink = AskingSink()
    media.play()
    # The start reaches the video sink while the main loop stands still.
    media.pipeline.get_state(Gst.SECOND)
    media.stop()
    assert sink.get_state(0)[1] == Gst.State.NULL
    print(n, flush=True)
assert asked == [True] * 5, asked
""")
    assert done == ["0", "1", "2", "3", "4"]
