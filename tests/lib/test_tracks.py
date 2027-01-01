"""Which streams play, and that choosing them never ends the process
(#332). A GStreamer assertion aborts Python, so those players run in a
process of their own. Fake sinks and local files, no real screen or
sound."""
import subprocess
import sys
from pathlib import Path

import gi
import pytest

from phosh_toolkit.media import Media, init
from phosh_toolkit.testing import run_until

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

init()
DATA = Path(__file__).resolve().parent / "data"
LIB = Path(__file__).resolve().parents[2] / "lib"
# 30 s of video, English and German sound and an embedded subtitle.
TRACKS = DATA / "tracks.mkv"
# Its first 0.4 s without the subtitle (ffmpeg -t 0.4 -c copy).
SHORT = DATA / "short.mkv"
missing = [e for e in ("playbin3", "matroskademux", "vorbisdec", "vp8dec")
           if Gst.ElementFactory.find(e) is None]
pytestmark = pytest.mark.skipif(bool(missing), reason=f"GStreamer lacks {missing}")

# The second sound track reaches decodebin3 only after the video's end did,
# with the video still in decodebin3's queue, as it can be on a busy
# device: decodebin3 then drops the video's input, and the video itself once
# it is played. The main loop stands still meanwhile.
LATE_TRACK = """
import sys, threading, time
sys.path.insert(0, sys.argv[1])
import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst
from phosh_toolkit.media import Media

context = GLib.MainContext.default()
context.acquire()

def spin(seconds, until=lambda: False):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        context.iteration(False) or time.sleep(0.001)

def player():
    media = Media(sys.argv[2], video=False)
    for name in ("audio_sink", "video_sink"):
        setattr(media.pipeline.props, name,
                Gst.ElementFactory.make("fakesink", None))
    video_over = threading.Event()

    def passing(pad, info):
        stream = pad.get_stream()
        video = stream and stream.get_stream_type() & Gst.StreamType.VIDEO
        kind = info.get_event().type
        if video and kind == Gst.EventType.EOS:
            video_over.set()
        elif stream and stream.get_stream_id().endswith("/003:003") \
                and kind == Gst.EventType.STREAM_COLLECTION:
            video_over.wait(1)
            time.sleep(0.005)
        return Gst.PadProbeReturn.OK

    def added(_decoder, pad):
        if pad.direction == Gst.PadDirection.SINK:
            pad.add_probe(Gst.PadProbeType.EVENT_DOWNSTREAM, passing)

    def slowly(pad, _info):
        if pad.get_stream().get_stream_type() & Gst.StreamType.VIDEO:
            time.sleep(0.02)
        return Gst.PadProbeReturn.OK

    def queued(_queue, pad):
        if pad.direction == Gst.PadDirection.SRC:
            pad.add_probe(Gst.PadProbeType.BUFFER, slowly)

    for name, handler in (("decodebin3", added), ("multiqueue", queued)):
        media.pipeline.iterate_all_by_element_factory_name(
            name).next()[1].connect("pad-added", handler)
    media.play()
    time.sleep(0.2)
    return media
"""


# 1.24.2 (Ubuntu 24.04, the CI host) ends with a segmentation fault within
# a few plays of such a clip, whatever Media does and without the late
# track. To run these two: docs/runtime-tests.md, "The toolkit's own tests".
short_clips = pytest.mark.skipif(
    Gst.version() < (1, 28),
    reason="GStreamer older than 1.28 crashes on a clip this short")


def run(code):
    result = subprocess.run(
        [sys.executable, "-c", LATE_TRACK + code, str(LIB), SHORT.as_uri()],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr[-2000:]
    return result.stdout.split()


@short_clips
def test_a_video_shorter_than_the_start_plays():
    """Media named both streams in an event when the video was gone, and
    GStreamer 1.28.6 ended the process, in 12 of 12 runs of one player."""
    assert run("""
for n in range(3):
    media = player()
    spin(5, lambda: media.ended or media.error)
    print("ended" if media.ended else media.error or "stuck", flush=True)
    media.stop()
""") == ["ended"] * 3


@short_clips
def test_another_sound_track_after_the_video_is_gone():
    """The same event, sent for the user's choice."""
    assert run("""
for n in range(3):
    media = player()
    spin(5, lambda: media.ended or media.error)
    media.select_audio(1)
    spin(0.3)
    print(media.audio_position, flush=True)
    media.stop()
""") == ["1"] * 3


def decoder(pipeline):
    return pipeline.iterate_all_by_element_factory_name("decodebin3").next()[1]


def selections(media):
    """(languages of the sound, number of subtitles) of every selection
    the pipeline reports, in order."""
    seen = []

    def on_message(_bus, message):
        if message.type == Gst.MessageType.STREAMS_SELECTED:
            streams = [message.streams_selected_get_stream(i)
                       for i in range(message.streams_selected_get_size())]
            seen.append((
                [s.get_tags().get_string("language-code")[1] for s in streams
                 if s.get_stream_type() & Gst.StreamType.AUDIO],
                sum(1 for s in streams
                    if s.get_stream_type() & Gst.StreamType.TEXT)))

    media.pipeline.get_bus().connect("message", on_message)
    return seen


@pytest.mark.parametrize("position, language",
                         [(None, "en"), (0, "en"), (1, "de"), (7, "en")])
def test_the_first_choice_is_the_right_one(position, language):
    """No selection of playbin3's own (the first sound track and the
    subtitle) that an event has to correct."""
    media = Media(TRACKS.as_uri(), video=False, audio_position=position)
    media.pipeline.props.audio_sink = Gst.ElementFactory.make("fakesink", None)
    seen = selections(media)
    try:
        media.play()
        run_until(lambda: seen or media.get_error(), 15)
        assert not media.get_error()
        assert seen[0] == ([language], 0)
    finally:
        media.stop()


def test_no_event_for_a_stream_decodebin3_lets_go(caplog):
    """Its input is gone, as after an early end: a change that names it
    waits. Here the input comes back, as the whole stream can after a
    jump back."""
    caplog.set_level("DEBUG", logger="phosh_toolkit.tracks")
    media = Media(TRACKS.as_uri(), video=False)
    sink = Gst.ElementFactory.make("fakesink", None)
    sink.props.sync = True
    media.pipeline.props.audio_sink = sink
    seen = selections(media)
    try:
        media.play()
        run_until(lambda: seen or media.get_error(), 15)
        queue = decoder(media.pipeline).iterate_all_by_element_factory_name(
            "multiqueue").next()[1]
        video = next(
            pad for pad in queue.sinkpads
            if pad.get_stream().get_stream_type() & Gst.StreamType.VIDEO)
        source = video.get_peer()
        # Nothing may flow while the pad has no peer: that is an error.
        block = source.add_probe(Gst.PadProbeType.BLOCK_DOWNSTREAM,
                                 lambda *_args: Gst.PadProbeReturn.OK)
        source.unlink(video)
        media.select_audio(1)
        before = media.get_timestamp()
        run_until(lambda: media.get_timestamp() > before + 300_000, 15)
        assert seen == [(["en"], 0)] and "select-streams" not in caplog.text
        source.link(video)
        source.remove_probe(block)
        run_until(lambda: len(seen) > 1 or media.get_error(), 15)
        assert not media.get_error()
        assert seen[-1] == (["de"], 0)
    finally:
        media.stop()


def test_a_choice_made_before_the_start_or_right_after_it_counts():
    for early in (True, False):
        media = Media(TRACKS.as_uri(), video=False)
        sink = Gst.ElementFactory.make("fakesink", None)
        sink.props.sync = True
        media.pipeline.props.audio_sink = sink
        seen = selections(media)
        try:
            if early:
                media.select_audio(1)
            media.play()
            if not early:
                # decodebin3 has asked, the main loop has not seen it yet.
                media.pipeline.get_state(5 * Gst.SECOND)
                media.select_audio(1)
            run_until(lambda: (["de"], 0) in seen or media.get_error(), 15)
            assert not media.get_error()
            assert seen[-1] == (["de"], 0)
        finally:
            media.stop()
