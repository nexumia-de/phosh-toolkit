"""Media playback with GStreamer's playbin and gtk4paintablesink
(phosh-toolkit docs/shared-connection.md).

Gtk.MediaFile can't be used: in GTK 4.20 (GNOME 51 runtime) its
GStreamer backend reads the URI through GIO (giostreamsrc), and the
Flatpak has no gvfs for http://, so the player got no data ("No input
stream provided by subclass", seen on Ephyra on the phone 2026-11-04).
playbin opens the proxy URL itself (souphttpsrc, hlsdemux).

The object offers the part of the GtkMediaStream API the player uses:
properties playing, prepared, ended, timestamp and duration (µs),
seekable, error, and the methods play, pause, set_playing, seek, stop.
On top: the choice of the audio track (select_audio) and position_now.
Subtitles are never played by GStreamer: an app that shows them draws
them itself (Ephyra, docs/decisions/subtitles-in-app.md there).
"""
import logging
import time
from urllib.parse import urlsplit

import gi

gi.require_version("Gst", "1.0")
from gi.repository import GLib, GObject, Gst  # noqa: E402

from phosh_toolkit import playbin  # noqa: E402
from phosh_toolkit import proxy as media_proxy  # noqa: E402
from phosh_toolkit.redact import redact  # noqa: E402

log = logging.getLogger("phosh_toolkit.media")

_initialized = False


def init():
    global _initialized
    if not _initialized:
        Gst.init(None)
        _initialized = True


def video_sink():
    """(sink element, Gdk.Paintable or None). gtk4paintablesink from
    gst-plugins-rs is in the GNOME runtime; inside glsinkbin it gets GL
    textures. Without it (some hosts, CI) frames are dropped."""
    init()
    sink = Gst.ElementFactory.make("gtk4paintablesink", None)
    if sink is None:
        log.info("gtk4paintablesink missing, video is not shown")
        return Gst.ElementFactory.make("fakesink", None), None
    paintable = sink.props.paintable
    context = paintable.props.gl_context if hasattr(paintable.props, "gl_context") else None
    if context is not None:
        glsink = Gst.ElementFactory.make("glsinkbin", None)
        if glsink is not None:
            glsink.props.sink = sink
            return glsink, paintable
    return sink, paintable


def select(streams, audio_position):
    """Stream ids to play from a stream collection (GstStream objects in
    collection order): the first video and the `audio_position`-th audio
    track (None: the first), never a subtitle. playbin3 by itself also
    shows the first embedded subtitle; a subtitle file through its
    `suburi` made later selections hang ("Still have streams to
    activate", GStreamer 1.28.7, 2026-11-04)."""
    def of(kind):
        return [s for s in streams if s.get_stream_type() & kind]
    videos = of(Gst.StreamType.VIDEO)
    audios = of(Gst.StreamType.AUDIO)
    chosen = [s.get_stream_id() for s in videos[:1]]
    if audios:
        position = audio_position if audio_position is not None and \
            0 <= audio_position < len(audios) else 0
        chosen.append(audios[position].get_stream_id())
    return chosen


# Seconds libsoup gets to see the end of a stream the proxy closed before
# the pipeline is torn down. Setting a pipeline with a request in flight
# to READY/NULL segfaulted in libsoup (g_input_stream_close in
# souphttpsrc's thread, nexumia-de/nauta#108); with the connection closed
# and 30 ms of grace it did not in 64 runs of 150 stops, against about
# one run in five before (waiting for READY first did not help).
SETTLE = 0.03
# Paths that are playlists: their segments lie in the same folder.
PLAYLISTS = (".m3u8", ".m3u", ".mpd")


class Media(GObject.Object):
    __gtype_name__ = "PhoshToolkitMedia"

    playing = GObject.Property(type=bool, default=False)
    prepared = GObject.Property(type=bool, default=False)
    ended = GObject.Property(type=bool, default=False)
    seekable = GObject.Property(type=bool, default=False)
    timestamp = GObject.Property(type=GObject.TYPE_INT64, default=0)
    duration = GObject.Property(type=GObject.TYPE_INT64, default=0)
    error = GObject.Property(type=str, default="")

    def __init__(self, uri, video=True, audio_position=None, proxy=None):
        """`video` False plays sound only (music). audio_position: which
        of the file's audio tracks plays, in file order; None: the
        first. `proxy`: the MediaProxy `uri` points to; normally left
        out, the serving proxy whose URLs `uri` is one is found by
        itself. stop() ends this player's streams first (see stop())."""
        super().__init__()
        self._proxy = proxy or media_proxy.find(uri)
        init()
        self.pipeline = playbin.make(uri)
        # The media proxy's secret is the first path segment of its URLs.
        parts = urlsplit(uri)
        self._secret = parts.path.split("/")[1] \
            if parts.scheme in ("http", "https") and parts.path.count("/") > 1 else ""
        # The server paths this player requests: for a playlist (HLS,
        # DASH) its folder, which holds the playlist and its segments,
        # whatever query the playlist has; else the file with its query.
        path = parts.path[len(self._secret) + 1:] if self._secret else ""
        if path.lower().endswith(PLAYLISTS):
            self._streams = path[:path.rfind("/") + 1]
        else:
            self._streams = path + "?" + parts.query if parts.query else path
        self.audio_position = audio_position
        self._video = video
        # (start, target) in µs of a jump that has not landed yet.
        self._jump = None
        self._collection = None
        self._prepared_start = False
        self._name = self.pipeline.get_name()
        self.paintable = None
        if video:
            sink, self.paintable = video_sink()
        else:
            sink = Gst.ElementFactory.make("fakesink", None)
        self.pipeline.props.video_sink = sink
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        self._bus_handler = bus.connect("message", self._on_message)
        self._tick = GLib.timeout_add(250, self._update_position)
        # No pausing on BUFFERING messages: with hlsdemux2 that left the
        # pipeline stuck after the start-up buffering (tested 2026-11-04);
        # the demuxer's own queues ride out short network stalls.

    # --- GtkMediaStream-like API -------------------------------------

    def get_playing(self):
        return self.playing

    def is_prepared(self):
        return self.prepared

    def get_ended(self):
        return self.ended

    def is_seekable(self):
        return self.seekable

    def get_timestamp(self):
        return self.timestamp

    def get_duration(self):
        return self.duration

    def get_error(self):
        return self.error or None

    def play(self):
        self.set_playing(True)

    def pause(self):
        self.set_playing(False)

    def set_playing(self, playing):
        """Like GtkMediaStream, "playing" is the requested state; it turns
        false by itself at the end or on an error."""
        if self.pipeline is None:
            return
        if playing and self.ended:
            self.ended = False
        if not self._prepared_start:
            self._prepared_start = True
            playbin.ready_video_sink(self.pipeline)
            playbin.start_decoder(self.pipeline)
        state = Gst.State.PLAYING if playing else Gst.State.PAUSED
        if self.pipeline.set_state(state) == Gst.StateChangeReturn.FAILURE:
            self._fail("Can\u2019t start playback")
            return
        if playing != self.playing:
            self.playing = playing

    def seek(self, timestamp):
        """Jump to `timestamp` µs, or with video to the key frame before
        it. A jump forward never ends before the place it started from:
        _check_jump() repeats it exactly when that key frame lies there."""
        if self.pipeline is None:
            return
        target = max(0, timestamp)
        if self._video:
            # While a jump is on its way the next one starts at its target.
            start = self._jump[1] if self._jump else self.position_now()
            self._jump = (start, target)
        self._seek(target, Gst.SeekFlags.KEY_UNIT)
        self.timestamp = target

    def _seek(self, target, how):
        self.pipeline.seek_simple(
            Gst.Format.TIME, Gst.SeekFlags.FLUSH | how, target * Gst.USECOND)

    def _check_jump(self):
        """Once the last jump landed: when it was to go forward and ended
        before its start, jump to the exact target. That decodes
        everything from the key frame on, so only then."""
        if self._jump is None or \
                self.pipeline.get_state(0)[0] == Gst.StateChangeReturn.ASYNC:
            return
        start, target = self._jump
        self._jump = None
        if target > start > self.position_now():
            # Where this one lands is not checked again: _jump stays None.
            self._seek(target, Gst.SeekFlags.ACCURATE)

    def select_audio(self, position):
        """Play the `position`-th audio track of the file, without
        restarting."""
        self.audio_position = position
        self._select_streams()

    def position_now(self):
        """The position in µs straight from the pipeline, between the
        250 ms updates of `timestamp` (e.g. for subtitle timing)."""
        if self.pipeline is None:
            return self.timestamp
        ok, value = self.pipeline.query_position(Gst.Format.TIME)
        return value // Gst.USECOND if ok and value >= 0 else self.timestamp

    def stop(self):
        """Stop for good. The pipeline and the paintable are released here,
        on the main thread: gtk4paintablesink aborts the process ("Value
        dropped on a different thread than where it was created") when
        Python's garbage collector frees it on another thread, e.g. one of
        the media proxy's, which happened in Ephyra after leaving the
        player (2026-11-04)."""
        if self.pipeline is None:
            return
        if self._proxy:
            self._proxy.end_streams(self._streams)
            time.sleep(SETTLE)
        if self._tick:
            GLib.source_remove(self._tick)
            self._tick = 0
        bus = self.pipeline.get_bus()
        if self._bus_handler:
            bus.disconnect(self._bus_handler)
            bus.remove_signal_watch()
            self._bus_handler = 0
        playbin.shut_down(self.pipeline)
        self.pipeline = None
        self.paintable = None
        if self.playing:
            self.playing = False

    # --- bus -----------------------------------------------------------

    def _redact(self, text):
        return redact(text, self._secret) if text else text

    def _fail(self, message):
        log.warning("playback: %s", self._redact(message))
        if self.playing:
            self.playing = False
        self.error = message

    def _on_message(self, bus, message):
        kind = message.type
        if kind == Gst.MessageType.ERROR:
            error, debug = message.parse_error()
            # GStreamer's debug text holds the URL: the media proxy's
            # secret and the query.
            log.debug("gst error: %s (%s)", self._redact(error.message),
                      self._redact(debug))
            self._fail(error.message)
        elif kind == Gst.MessageType.EOS:
            self.ended = True
            if self.playing:
                self.playing = False
        elif kind in (Gst.MessageType.DURATION_CHANGED, Gst.MessageType.ASYNC_DONE,
                      Gst.MessageType.STATE_CHANGED):
            self._update_state()
        elif kind == Gst.MessageType.STREAM_COLLECTION:
            self._collection = message.parse_stream_collection()
            self._select_streams()

    def _select_streams(self):
        if self._collection is None or self.pipeline is None:
            return
        streams = [self._collection.get_stream(i)
                   for i in range(self._collection.get_size())]
        chosen = select(streams, self.audio_position)
        if chosen:
            self.pipeline.send_event(Gst.Event.new_select_streams(chosen))

    def _query_duration(self):
        ok, value = self.pipeline.query_duration(Gst.Format.TIME)
        if ok and value > 0 and value // Gst.USECOND != self.duration:
            self.duration = value // Gst.USECOND

    def _query_seekable(self):
        query = Gst.Query.new_seeking(Gst.Format.TIME)
        if self.pipeline.query(query):
            seekable = query.parse_seeking()[1]
            if seekable != self.seekable:
                self.seekable = seekable

    def _update_state(self):
        """prepared and duration from the pipeline's current state, read
        directly instead of from STATE_CHANGED messages: with playbin3 and
        hlsdemux2 the bus delivered only NULL -> READY although the
        pipeline played (2026-11-04)."""
        self._check_jump()
        state = self.pipeline.get_state(0)[1]
        if state in (Gst.State.PAUSED, Gst.State.PLAYING) and not self.prepared:
            self._query_duration()
            self._query_seekable()
            self.prepared = True
        elif self.prepared and not self.duration:
            self._query_duration()
        if (self.ended or self.error) and self.playing:
            self.playing = False

    def _update_position(self):
        self._update_state()
        ok, value = self.pipeline.query_position(Gst.Format.TIME)
        if ok and value >= 0:
            position = value // Gst.USECOND
            if abs(position - self.timestamp) >= 100_000:
                self.timestamp = position
        return GLib.SOURCE_CONTINUE
