"""The playbin player through the media proxy, with a WAV file made here."""
import io
import math
import struct
import threading
import time
import wave
from pathlib import Path

import pytest

from phosh_toolkit.http import Client
from phosh_toolkit.media import Media, init
from phosh_toolkit.proxy import MediaProxy
from phosh_toolkit.testing import run_until

gi = pytest.importorskip("gi")
gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

init()
needed = ("playbin3", "wavparse", "souphttpsrc")
# tracks.mkv (made with ffmpeg's smptebars and sine): 30 s VP8 video,
# English and German Vorbis audio, an embedded English SRT subtitle.
TRACKS = Path(__file__).resolve().parent / "data" / "tracks.mkv"
missing = [e for e in needed if Gst.ElementFactory.find(e) is None]
pytestmark = pytest.mark.skipif(bool(missing), reason=f"GStreamer lacks {missing}")


def tone(seconds=2.0, rate=8000):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * n / rate)))
            for n in range(int(seconds * rate))))
    return out.getvalue()


@pytest.fixture
def url(server, monkeypatch):
    import conftest
    monkeypatch.setattr(conftest, "MEDIA", tone())
    http = Client("Test/1.0")
    proxy = MediaProxy(lambda path: (http, server.url + path, {}))
    yield proxy.url("/media")
    proxy.stop()


def make(url):
    media = Media(url, video=False)
    # No sound card in CI: a clocked fakesink keeps real-time playback.
    sink = Gst.ElementFactory.make("fakesink", None)
    sink.props.sync = True
    media.pipeline.props.audio_sink = sink
    return media


def test_plays_pauses_seeks_and_ends(url):
    media = make(url)
    media.play()
    run_until(lambda: media.get_timestamp() > 300_000 or media.get_error(), 15)
    assert not media.get_error()
    assert media.is_prepared() and media.get_playing()
    assert 1_900_000 < media.get_duration() < 2_100_000
    media.pause()
    run_until(lambda: not media.get_playing(), 5)
    media.seek(1_500_000)
    media.play()
    run_until(lambda: media.get_ended() or media.get_error(), 15)
    assert media.get_ended() and not media.get_error()
    assert not media.get_playing()
    media.stop()


def element(pipeline, kind):
    """The pipeline's first element made by the factory `kind`."""
    found = pipeline.iterate_all_by_element_factory_name(kind).next()[1]
    assert found is not None, kind
    return found


def test_a_source_faster_than_the_decoder_still_starts(tmp_path):
    """uridecodebin3 starts the source before it takes decodebin3 to
    PAUSED. Data that arrived in between was refused as flushing, and the
    song never started, without an error (nexumia-de/nauta#156). Here the
    source always wins: the thread that changes the states sleeps between
    the two."""
    path = tmp_path / "tone.wav"
    path.write_bytes(tone())
    media = make(path.as_uri())
    decoder = element(media.pipeline, "uridecodebin3")
    main = threading.get_ident()
    slept = []

    def source_started(*_args):
        if threading.get_ident() == main and not slept:
            slept.append(True)
            time.sleep(0.3)

    # Sent between the two state changes, with no lock held.
    decoder.connect("notify::current-uri", source_started)
    media.play()
    try:
        assert slept
        run_until(lambda: media.get_timestamp() > 200_000 or media.get_error(), 5)
        assert not media.get_error()
    finally:
        media.stop()


def test_undecodable_data_is_an_error(server):
    # Without the monkeypatch /media serves bytes that are not audio.
    http = Client("Test/1.0")
    proxy = MediaProxy(lambda path: (http, server.url + path, {}))
    try:
        media = make(proxy.url("/media"))
        media.play()
        run_until(lambda: media.get_error(), 15)
        assert not media.get_playing()
        media.stop()
    finally:
        proxy.stop()


def test_playback_moves_to_the_new_route(server, monkeypatch):
    """The route changes mid-song (Wi-Fi gone): reroute() cuts the stream,
    GStreamer's HTTP source reconnects with a Range and the song goes on
    from the other address."""
    import conftest
    from conftest import FakeServer
    monkeypatch.setattr(conftest, "MEDIA", tone(seconds=20.0))
    # Served a little faster than it plays (16 kB/s), so GStreamer is
    # still reading when the route changes.
    server.media_rate = 24000
    other = FakeServer("server-b").start()
    http = Client("Test/1.0")
    current = {"url": server.url}
    proxy = MediaProxy(lambda path: (http, current["url"] + path, {}))
    try:
        media = make(proxy.url("/media"))
        media.play()
        run_until(lambda: media.get_timestamp() > 1_000_000 or media.get_error(), 15)
        assert not media.get_error()
        current["url"] = other.url
        proxy.reroute()
        run_until(lambda: any(p == "/media" for m, p, h in other.requests)
                  or media.get_error(), 15)
        before = media.get_timestamp()
        run_until(lambda: media.get_timestamp() > before + 1_000_000
                  or media.get_error(), 15)
        assert not media.get_error() and media.get_playing()
        ranges = [h.get("Range") for m, p, h in other.requests if p == "/media"]
        assert ranges and ranges[0] and not ranges[0].startswith("bytes=0-")
        media.stop()
    finally:
        proxy.stop()
        other.stop()


def test_stop_releases_the_pipeline_on_the_main_thread(url):
    # gtk4paintablesink aborts the process when it is freed on another
    # thread; Python's garbage collector may run on a proxy thread, so
    # stop() leaves nothing of the pipeline behind.
    media = make(url)
    media.play()
    run_until(lambda: media.is_prepared() or media.get_error(), 15)
    media.stop()
    assert media.pipeline is None and media.paintable is None
    media.seek(0)
    media.set_playing(True)
    holder = [media]
    media = None    # the list holds the last reference now
    thread = threading.Thread(target=holder.clear)
    thread.start()
    thread.join()


def test_stop_ends_the_proxy_streams_first(server, monkeypatch):
    # Stopping with a request in flight crashed libsoup about one run in
    # five (nexumia-de/nauta#108): stop() closes the proxy's streams and
    # gives libsoup a moment before it tears the pipeline down.
    import conftest
    monkeypatch.setattr(conftest, "MEDIA", tone(60))
    proxy = MediaProxy(lambda path: (Client("Test/1.0"),
                                     server.url + path, {}))
    try:
        for _ in range(8):
            media = Media(proxy.url("/media"), video=False, proxy=proxy)
            sink = Gst.ElementFactory.make("fakesink", None)
            sink.props.sync = True
            media.pipeline.props.audio_sink = sink
            media.play()
            run_until(lambda: media.is_prepared() or media.get_error(), 15)
            media.stop()
            assert media.pipeline is None
            assert not proxy._active
    finally:
        proxy.stop()


def test_media_finds_its_proxy_by_itself(server):
    proxy = MediaProxy(lambda path: (Client("Test/1.0"),
                                     server.url + path, {}))
    other = MediaProxy(lambda path: None)
    try:
        media = Media(proxy.url("/media?id=1"), video=False)
        assert media._proxy is proxy
        assert media._streams == "/media?id=1"
        assert Media(proxy.url("/a/b.m3u8"), video=False)._streams == "/a/"
        # Jellyfin's transcoded HLS: the playlist has a query, and its
        # segments lie below the playlist's folder with their own query.
        hls = Media(proxy.url("/videos/abc/master.m3u8?MediaSourceId=abc"
                              "&PlaySessionId=s"), video=False)._streams
        assert hls == "/videos/abc/"
        assert "/videos/abc/hls1/main/0.ts?PlaySessionId=s".startswith(hls)
        assert Media(proxy.url("/song.flac"), video=False)._streams == \
            "/song.flac"
        assert Media(TRACKS.as_uri(), video=False)._proxy is None
        explicit = Media(proxy.url("/x"), video=False, proxy=other)
        assert explicit._proxy is other
    finally:
        proxy.stop()
        other.stop()
    # A stopped proxy is no longer found.
    assert Media("http://127.0.0.1:1/s/x", video=False)._proxy is None


def test_end_streams_cuts_only_the_prefix_and_waiting_requests():
    from gi.repository import Gio
    proxy = MediaProxy(lambda path: None)
    mine, theirs = Gio.Cancellable(), Gio.Cancellable()
    proxy._active = {mine: "/Videos/1/a?x=1", theirs: "/Videos/2/a"}
    proxy.end_streams("/Videos/1/", timeout=0.01)
    assert mine.is_cancelled() and not theirs.is_cancelled()
    proxy.end_streams(timeout=0.01)
    assert theirs.is_cancelled()


def test_request_waiting_for_headers_is_cut(server):
    # forward() answers at once, the upstream never answers the headers.
    import threading
    import time as _time
    import socket as _socket
    silent = _socket.socket()
    silent.bind(("127.0.0.1", 0))
    silent.listen(5)
    url = f"http://127.0.0.1:{silent.getsockname()[1]}"
    proxy = MediaProxy(lambda path: (Client("Test/1.0"), url + path, {}))
    try:
        result = []

        def ask():
            c = _socket.create_connection(
                ("127.0.0.1", int(proxy.url("/").split(":")[2].split("/")[0])))
            c.sendall(f"GET /{proxy.secret}/x HTTP/1.1\r\nHost: a\r\n\r\n".encode())
            result.append(c.recv(100))

        t = threading.Thread(target=ask)
        t.start()
        deadline = _time.monotonic() + 5
        while not proxy._active and _time.monotonic() < deadline:
            _time.sleep(0.01)
        assert proxy._active
        started = _time.monotonic()
        proxy.end_streams()
        assert _time.monotonic() - started < 0.4
        assert not proxy._active
        t.join(5)
        assert result == [b""]
    finally:
        proxy.stop()
        silent.close()


def test_end_streams_returns_at_once_when_nothing_runs():
    proxy = MediaProxy(lambda path: None)
    proxy.end_streams()


@pytest.mark.skipif(any(Gst.ElementFactory.find(e) is None
                        for e in ("matroskademux", "vorbisdec")),
                    reason="GStreamer lacks Matroska or Vorbis")
def test_chosen_audio_track_and_no_subtitle():
    media = Media(TRACKS.as_uri(), video=False, audio_position=1)
    media.pipeline.props.audio_sink = Gst.ElementFactory.make("fakesink", None)
    selected = []

    def on_message(bus, message):
        if message.type == Gst.MessageType.STREAMS_SELECTED:
            selected[:] = [message.streams_selected_get_stream(i)
                           for i in range(message.streams_selected_get_size())]

    def chosen():
        audio = [s.get_tags().get_string("language-code")[1] for s in selected
                 if s.get_stream_type() & Gst.StreamType.AUDIO]
        texts = [s for s in selected if s.get_stream_type() & Gst.StreamType.TEXT]
        return audio, len(texts)

    media.pipeline.get_bus().connect("message", on_message)
    try:
        media.play()
        # playbin3 first announces its own choice (English and the
        # embedded subtitle), then the chosen one.
        run_until(lambda: chosen() == (["de"], 0) or media.get_error(), 15)
        assert not media.get_error()
        # Switching needs no restart.
        media.select_audio(0)
        run_until(lambda: chosen() == (["en"], 0) or media.get_error(), 15)
        assert not media.get_error()
        assert media.position_now() > 0
    finally:
        media.stop()


def test_gstreamer_error_log_has_no_secret_and_no_query(server, caplog):
    # GStreamer's debug text of an HTTP error holds the full URL.
    caplog.set_level("DEBUG", logger="phosh_toolkit.media")
    http = Client("Test/1.0")
    proxy = MediaProxy(lambda path: (http, server.url + path, {}))
    try:
        media = make(proxy.url("/missing?api_key=token"))
        media.play()
        run_until(lambda: media.get_error(), 15)
        media.stop()
        secret = proxy.secret
    finally:
        proxy.stop()
    logged = caplog.text
    assert "gst error" in logged and "/missing" in logged
    assert secret not in logged and "api_key" not in logged
