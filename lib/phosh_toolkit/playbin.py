"""GStreamer's playbin3 as `media.Media` uses it: made without subtitles,
started and shut down so that neither the song nor the main loop gets
stuck (phosh-toolkit docs/shared-connection.md, "Media proxy and
player"). Only the order of state changes is here; what plays and what
the app sees is `Media`'s job."""
from gi.repository import Gst

# GST_PLAY_FLAG_TEXT of playbin's "flags"; the type has no GIR.
FLAG_TEXT = 1 << 2
# Longest wait in shut_down() for a start that is still running.
START_LIMIT = 200 * Gst.MSECOND


def make(uri):
    """The pipeline for `uri`, without a place for subtitles. playbin3
    selects an embedded subtitle by itself and builds an overlay around
    the video for it; when Media then selected the streams without it (as
    it did before tracks.py answered first), playsink removed the overlay
    again, holding its lock while it waited for the video thread. With a
    paused video that thread waits for the sink, and shut_down() waited
    for the lock for good, the app frozen
    (nexumia-de/phosh-toolkit#211)."""
    pipeline = Gst.ElementFactory.make("playbin3", None) or \
        Gst.ElementFactory.make("playbin", None)
    pipeline.props.flags = int(pipeline.props.flags) & ~FLAG_TEXT
    pipeline.props.uri = uri
    return pipeline


def ready_video_sink(pipeline):
    """Take the video sink to READY before the pipeline starts. Call it on
    the main thread. gtk4paintablesink asks the main thread for the
    display on its way from NULL to READY and waits for the answer.
    playsink makes that step on a streaming thread while it holds its
    lock, unless the sink is READY already. A shut_down() in that moment
    waited on the main thread for the same lock: the app was frozen
    (GStreamer 1.28.6, nexumia-de/phosh-toolkit#314). A failure is left to
    playsink, which tries again and reports it. shut_down() takes the sink
    back to NULL with the pipeline."""
    sink = pipeline.props.video_sink
    if sink is not None:
        sink.set_state(Gst.State.READY)


def start_decoder(pipeline):
    """Take decodebin3 to PAUSED before the pipeline starts its source.
    uridecodebin3 (GStreamer 1.24.2, the same code in 1.28.7) starts
    the source first: when a local file's data then reached decodebin3
    too early, it was refused as flushing, the source stopped for good
    and the song never started, without an error (nexumia-de/nauta#156).
    A failure is left to the state change that follows."""
    if pipeline.set_state(Gst.State.READY) == Gst.StateChangeReturn.FAILURE:
        return
    found, decoder = pipeline.iterate_all_by_element_factory_name(
        "decodebin3").next()
    if found == Gst.IteratorResult.OK:
        decoder.set_state(Gst.State.PAUSED)


def shut_down(pipeline):
    """To NULL, but first let a start that is still running finish.
    While the pipeline starts, urisourcebin's typefind thread takes the
    bin's state lock to add its parser. A stop right after the start
    took that lock first and then waited for that thread: both waited
    for good (GStreamer 1.24.2, nexumia-de/phosh-toolkit#211). Waiting
    for the start holds no lock; a start that takes longer than
    START_LIMIT (a slow server) is cut off."""
    pipeline.get_state(START_LIMIT)
    pipeline.set_state(Gst.State.READY)
    pipeline.get_state(Gst.SECOND)
    pipeline.set_state(Gst.State.NULL)
