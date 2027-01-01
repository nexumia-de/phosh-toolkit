"""Where a jump lands (#322): forward never before the place it started
from, back never after it. tracks.mkv has key frames only at 0, 12.8 and
25.6 s. Fake sinks that keep real time, no real screen or decoder speed."""
from pathlib import Path

import gi
import pytest

from phosh_toolkit import media as media_module
from phosh_toolkit.media import Media, init
from phosh_toolkit.testing import run_until

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

init()
TRACKS = Path(__file__).resolve().parent / "data" / "tracks.mkv"
missing = [e for e in ("playbin3", "matroskademux", "vorbisdec", "vp8dec")
           if Gst.ElementFactory.find(e) is None]
pytestmark = pytest.mark.skipif(bool(missing), reason=f"GStreamer lacks {missing}")
SECOND = 1_000_000


def clocked_sink():
    sink = Gst.ElementFactory.make("fakesink", None)
    sink.props.sync = True
    return sink


def settled(media):
    return media.pipeline.get_state(0)[0] == Gst.StateChangeReturn.SUCCESS


def landed(media):
    return media._jump is None and settled(media)


@pytest.fixture
def player(monkeypatch):
    """player(start, playing, video): a player at `start` seconds."""
    monkeypatch.setattr(media_module, "video_sink", lambda: (clocked_sink(), None))
    made = []

    def start(at, playing=False, video=True):
        media = Media(TRACKS.as_uri(), video=video)
        made.append(media)
        media.pipeline.props.audio_sink = clocked_sink()
        media.set_playing(playing)
        run_until(lambda: media.is_prepared() and settled(media), 15)
        # Exactly there, whatever seek() does.
        media.pipeline.seek_simple(
            Gst.Format.TIME, Gst.SeekFlags.FLUSH | Gst.SeekFlags.ACCURATE,
            int(at * Gst.SECOND))
        run_until(lambda: settled(media)
                  and media.position_now() >= int(at * SECOND), 15)
        return media

    yield start
    for media in made:
        media.stop()


def jump(media, *targets):
    """The position in seconds after jumps to `targets` right after each
    other."""
    for target in targets:
        media.seek(int(target * SECOND))
    run_until(lambda: landed(media), 15)
    assert not media.get_error()
    return media.position_now() / SECOND


@pytest.mark.parametrize("playing", [False, True])
@pytest.mark.parametrize("start, target", [(1, 11), (1, 5), (14, 24), (26, 28)])
def test_forward_without_a_key_frame_between_lands_on_the_target(
        player, start, target, playing):
    assert jump(player(start, playing), target) == pytest.approx(target, abs=0.5)


def test_forward_past_a_key_frame_stays_on_the_key_frame(player):
    # The quick jump: nothing is decoded up to the target.
    assert jump(player(5), 15) == pytest.approx(12.8, abs=0.1)


@pytest.mark.parametrize("start, target", [(11, 1), (24, 14), (14, 13)])
def test_back_never_lands_after_the_start(player, start, target):
    assert jump(player(start), target) <= target


def test_forward_twice_at_once_passes_the_first_target(player):
    # The second jump starts where the first one was going.
    assert jump(player(13), 18, 23) == pytest.approx(23, abs=0.5)


def test_back_right_after_forward_goes_back(player):
    assert jump(player(14), 24, 13) == pytest.approx(12.8, abs=0.1)


def test_forward_to_the_end_ends(player):
    media = player(27, playing=True)
    media.seek(media.get_duration())
    run_until(lambda: media.get_ended() or media.get_error(), 10)
    assert media.get_ended() and not media.get_error()


def test_timestamp_never_shows_the_early_landing(player):
    media = player(1, playing=True)
    seen = []
    media.connect("notify::timestamp", lambda *_: seen.append(media.timestamp))
    media.seek(11 * SECOND)
    run_until(lambda: media.timestamp > 11.3 * SECOND or media.get_error(), 10)
    assert min(seen) >= 11 * SECOND


def test_sound_only_keeps_the_quick_jump(player):
    # An exact jump can read a whole song over the network first.
    # The file's video makes the early landing visible here.
    assert jump(player(1, video=False), 11) < 1
