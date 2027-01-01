"""Which of a file's streams playbin3 plays: the first video and one audio
track, never a subtitle (phosh-toolkit docs/shared-connection.md, "Media
proxy and player"). `media.Media` uses it; apps call Media.select_audio().

GStreamer offers two ways to choose. The `select-streams` event names
streams decodebin3 may have finished already, and GStreamer 1.28 then ends
the whole process (nexumia-de/phosh-toolkit#332). So the first choice is
the answer to decodebin3's `select-stream` signal, given before anything
plays, and the event is only sent to change that choice."""
import logging

from gi.repository import Gst

log = logging.getLogger("phosh_toolkit.tracks")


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


def _first(pipeline, factory):
    found, element = pipeline.iterate_all_by_element_factory_name(factory).next()
    return element if found == Gst.IteratorResult.OK else None


def _sink_pads(element):
    """Its sink pads now. Not `element.sinkpads`: that walks GStreamer's
    own list without its lock, while decodebin3 may free a pad of it on a
    streaming thread."""
    pads = []
    iterator = element.iterate_sink_pads()
    while True:
        result, pad = iterator.next()
        if result == Gst.IteratorResult.OK:
            pads.append(pad)
        elif result == Gst.IteratorResult.RESYNC:
            pads.clear()
            iterator.resync()
        else:
            return pads


def _made_by(element, factory):
    made_by = element.get_factory() if isinstance(element, Gst.Element) else None
    return made_by is not None and made_by.get_name() == factory


class Tracks:
    """The choice for one pipeline. Everything but _answer() runs on the
    main thread."""

    def __init__(self, pipeline, audio_position=None):
        self.audio_position = audio_position
        self._pipeline = pipeline
        self._collection = None
        # Adaptive sources (HLS, DASH) choose themselves, not decodebin3.
        # Such a source announces its streams on the bus before decodebin3
        # does; of other sources only decodebin3's message comes through.
        self._source_chooses = False
        # What decodebin3 was told last, and for which collection.
        self._told = (None, [])
        self._decoder = _first(pipeline, "uridecodebin3")
        self._handler = self._decoder.connect("select-stream", self._answer) \
            if self._decoder is not None else 0

    def close(self):
        """After the pipeline was shut down: let go of it."""
        if self._handler:
            self._decoder.disconnect(self._handler)
            self._handler = 0
        self._pipeline = self._decoder = self._collection = None
        self._told = (None, [])

    def _choice(self, collection):
        return select([collection.get_stream(i)
                       for i in range(collection.get_size())],
                      self.audio_position)

    def _answer(self, _decoder, collection, stream):
        """decodebin3 asks about each stream of a collection: 1 play it,
        0 don't, -1 decide yourself. On a streaming thread, with
        decodebin3's lock held: no call into the pipeline here. All
        streams of one collection get their answer from the same choice,
        also when select_audio() comes in between."""
        known, chosen = self._told
        if known != collection:
            chosen = self._choice(collection)
            self._told = (collection, chosen)
        return int(stream.get_stream_id() in chosen) if chosen else -1

    def collected(self, message):
        """A STREAM_COLLECTION message from the bus."""
        self._collection = message.parse_stream_collection()
        if not _made_by(message.src, "decodebin3"):
            self._source_chooses = True
        if self._source_chooses:
            self._told = (None, [])
        self.update()

    def select_audio(self, position):
        self.audio_position = position
        self.update()

    def update(self):
        """Ask for the choice if it is not what decodebin3 was told.
        Called again and again while the pipeline runs: a change that is
        not possible yet, or not any more until the user jumps back,
        waits."""
        if self._collection is None or self._pipeline is None:
            return
        chosen = self._choice(self._collection)
        known, told = self._told
        if not chosen or (known == self._collection and told == chosen):
            return
        if not self._source_chooses and not self._in_decoder(chosen):
            return
        self._told = (self._collection, chosen)
        log.debug("select-streams: %d streams", len(chosen))
        self._pipeline.send_event(Gst.Event.new_select_streams(chosen))

    def _in_decoder(self, chosen):
        """Whether decodebin3 has all these streams and keeps them. It
        drops the input of a stream that ended before the next one
        started, and then the stream itself once it is played: naming it
        in an event is what ends the process. Such a stream's pad in
        decodebin3's multiqueue has no peer any more."""
        decoder = _first(self._pipeline, "decodebin3")
        queue = _first(decoder, "multiqueue") if decoder is not None else None
        if queue is None:
            return False
        there = set()
        for pad in _sink_pads(queue):
            out = queue.get_static_pad(pad.get_name().replace("sink", "src", 1))
            if out is not None and pad.is_linked():
                there.add(out.get_stream_id())
        return there.issuperset(chosen)
